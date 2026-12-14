# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Cross-platform fail-open lifecycle hooks for Antigravity and Claude Code."""

import ctypes
import json
import os
import subprocess
import sys
import time

SOURCE_EXTENSIONS = {
    ".kt", ".kts", ".java", ".py", ".js", ".ts", ".jsx", ".tsx",
    ".mjs", ".cjs", ".php", ".go", ".rs", ".cs", ".dart", ".gd",
    ".c", ".cpp", ".h", ".hpp", ".vue", ".svelte", ".rb", ".swift",
}
IGNORED_DIR_PARTS = {
    ".locrag", ".rag", ".git", ".gradle", "build", "dist", "out", "target",
    "node_modules", "vendor", ".venv", "venv", "__pycache__",
}


def _resolve_target(target_path: str, workspace_paths: list[str], cwd: str) -> str | None:
    if not target_path or not isinstance(target_path, str):
        return None
    if os.path.isabs(target_path):
        return os.path.abspath(target_path)
    candidates = ([cwd] if cwd else []) + (workspace_paths or [])
    for base in candidates:
        if not base:
            continue
        joined = os.path.abspath(os.path.join(base, target_path))
        if os.path.exists(joined):
            return joined
    if cwd:
        return os.path.abspath(os.path.join(cwd, target_path))
    return None


def _storage_dir_for_workspace(ws: str) -> str | None:
    modern = os.path.join(ws, ".locrag")
    legacy = os.path.join(ws, ".rag")
    if os.path.isdir(modern) or os.path.isfile(os.path.join(modern, "codebase.db")):
        return modern
    if os.path.isdir(legacy) or os.path.isfile(os.path.join(legacy, "codebase.db")):
        return legacy
    return None


def _is_valid_workspace_candidate(ws: str, abs_target: str, require_db: bool) -> bool:
    ws_norm = os.path.normcase(ws)
    target_norm = os.path.normcase(abs_target)
    try:
        if os.path.commonpath([ws_norm, target_norm]) != ws_norm:
            return False
    except ValueError:
        return False
    if target_norm == ws_norm:
        return False
    rel = os.path.relpath(abs_target, ws)
    parts = {p.lower() for p in rel.replace("\\", "/").split("/")[:-1] if p}
    if parts & IGNORED_DIR_PARTS:
        return False

    storage = _storage_dir_for_workspace(ws)
    if not storage:
        return False
    if require_db:
        return os.path.isfile(os.path.join(storage, "codebase.db"))
    return True


def _find_rag_workspace(
    target_path: str,
    workspace_paths: list[str] | None,
    cwd: str | None,
    require_db: bool = False,
) -> tuple[str, str] | None:
    candidates: list[str] = []
    for raw in list(workspace_paths or []) + ([cwd] if cwd else []):
        if raw and isinstance(raw, str):
            ab = os.path.abspath(raw)
            if ab not in candidates:
                candidates.append(ab)

    abs_target = _resolve_target(target_path, candidates, cwd or "")
    if not abs_target:
        return None

    candidates.sort(key=lambda p: len(os.path.normcase(p)), reverse=True)
    for ws in candidates:
        if _is_valid_workspace_candidate(ws, abs_target, require_db=require_db):
            return ws, abs_target

    user_home_norm = os.path.normcase(os.path.abspath(os.path.expanduser("~")))
    cur = os.path.dirname(abs_target)
    while cur:
        cur_norm = os.path.normcase(cur)
        parent = os.path.dirname(cur)
        if cur_norm == user_home_norm or parent == cur:
            break
        if _is_valid_workspace_candidate(cur, abs_target, require_db=require_db):
            return cur, abs_target
        cur = parent

    return None


def _count_lines_fast(abs_path: str) -> int:
    with open(abs_path, "rb") as f:
        data = f.read()
    if not data:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


def _extract_hook_context(payload: dict) -> tuple[str, dict, str | None, int | None, int | None]:
    """Detect Antigravity vs Claude Code hook schema and normalize tool path + line slice."""
    if "tool_input" in payload or "hook_event_name" in payload:
        args = payload.get("tool_input") or {}
        if not isinstance(args, dict):
            args = {}
        target = str(args.get("file_path") or args.get("path") or "")
        offset = args.get("offset")
        limit = args.get("limit")
        start = int(offset) if offset is not None else None
        end = (max(1, start or 1) + int(limit) - 1) if limit is not None else None
        return "claude", args, target, start, end

    args = (payload.get("toolCall") or {}).get("args") or {}
    if not isinstance(args, dict):
        args = {}
    target = str(args.get("Path") or args.get("AbsolutePath") or args.get("TargetFile") or "")
    raw_start = args.get("StartLine")
    raw_end = args.get("EndLine")
    start = int(raw_start) if raw_start is not None else None
    end = int(raw_end) if raw_end is not None else None
    return "antigravity", args, target, start, end


def handle_pre_read(payload: dict) -> dict:
    agent_kind, _args, target, raw_start, raw_end = _extract_hook_context(payload)
    allow_resp = {} if agent_kind == "claude" else {"decision": "allow"}

    _, ext = os.path.splitext(target.lower())
    if ext not in SOURCE_EXTENSIONS:
        return allow_resp

    found = _find_rag_workspace(
        target,
        payload.get("workspacePaths"),
        payload.get("cwd"),
        require_db=False,
    )
    if not found:
        return allow_resp

    ws, abs_target = found
    if not os.path.isfile(abs_target):
        return allow_resp

    line_count = _count_lines_fast(abs_target)
    if line_count <= 150:
        return allow_resp

    eff_start = max(1, raw_start if raw_start is not None else 1)
    eff_end = min(line_count, raw_end if raw_end is not None else line_count)
    requested = max(0, eff_end - eff_start + 1)

    if requested <= 150:
        return allow_resp

    rel_path = os.path.relpath(abs_target, ws).replace("\\", "/")
    scripts_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    bundled_cli = os.path.join(scripts_dir, "locrag_cli.py")
    fallback_cmd = (
        f'python "{bundled_cli}" outline "{rel_path}"'
        if os.path.isfile(bundled_cli)
        else f'python -m locrag outline "{rel_path}"'
    )
    reason = (
        f"File {rel_path} has {line_count} lines (>150) in a locrag workspace. "
        f'Use locrag first (`locrag outline "{rel_path}"` or `locrag get "{rel_path}" --symbol <name> --raw`, '
        f"or `{fallback_cmd}`), or read a slice <= 150 lines."
    )
    if agent_kind == "claude":
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
    return {"decision": "deny", "reason": reason}


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            err = ctypes.GetLastError()
            return err == ERROR_ACCESS_DENIED
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _write_pending_stamp(pending_file: str) -> str:
    stamp = f"{time.time_ns()}:{os.getpid()}"
    with open(pending_file, "w", encoding="utf-8") as f:
        f.write(stamp)
    return stamp


def _read_pending_stamp(pending_file: str) -> str:
    try:
        with open(pending_file, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _read_lock_info(lock_file: str) -> tuple[int, float]:
    try:
        with open(lock_file, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
        pid = int(lines[0].strip()) if len(lines) >= 1 and lines[0].strip() else 0
        ts = float(lines[1].strip()) if len(lines) >= 2 and lines[1].strip() else os.path.getmtime(lock_file)
        return pid, ts
    except Exception:
        try:
            return 0, os.path.getmtime(lock_file)
        except OSError:
            return 0, 0.0


def _write_lock_info(lock_file: str, pid: int, ts: float | None = None):
    now = ts if ts is not None else time.time()
    with open(lock_file, "w", encoding="utf-8") as f:
        f.write(f"{pid}\n{now:.3f}\n")


def _spawn_sync_worker(ws: str) -> subprocess.Popen:
    cmd = [sys.executable, os.path.abspath(__file__), "sync-worker", ws]
    src_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    if src_root not in existing_pp.split(os.pathsep):
        env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_pp}" if existing_pp else src_root

    popen_kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "env": env,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **popen_kwargs)


def handle_post_write(payload: dict) -> dict:
    if payload.get("error"):
        return {}
    _agent_kind, _args, target, _start, _end = _extract_hook_context(payload)
    found = _find_rag_workspace(
        target,
        payload.get("workspacePaths"),
        payload.get("cwd"),
        require_db=True,
    )
    if not found:
        return {}

    ws, _ = found
    storage_dir = _storage_dir_for_workspace(ws)
    if not storage_dir:
        return {}

    pending_file = os.path.join(storage_dir, ".sync_pending")
    lock_file = os.path.join(storage_dir, ".sync_worker.lock")

    _write_pending_stamp(pending_file)

    for _attempt in range(2):
        try:
            fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
        except FileExistsError:
            pid, ts = _read_lock_info(lock_file)
            age = time.time() - ts if ts > 0 else 9999.0
            if (pid > 0 and _is_pid_alive(pid) and age < 180.0) or (pid == 0 and age < 5.0):
                return {}
            try:
                os.remove(lock_file)
            except OSError:
                pass
            continue

        try:
            proc = _spawn_sync_worker(ws)
            _write_lock_info(lock_file, proc.pid)
        except Exception:
            try:
                if os.path.exists(lock_file):
                    os.remove(lock_file)
            except OSError:
                pass
        return {}

    return {}


def run_sync_worker(ws: str):
    ws = os.path.abspath(ws)
    storage_dir = _storage_dir_for_workspace(ws)
    if not storage_dir or not os.path.isdir(storage_dir):
        return

    pending_file = os.path.join(storage_dir, ".sync_pending")
    lock_file = os.path.join(storage_dir, ".sync_worker.lock")
    src_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    if src_root not in existing_pp.split(os.pathsep):
        env["PYTHONPATH"] = f"{src_root}{os.pathsep}{existing_pp}" if existing_pp else src_root

    my_pid = os.getpid()

    def _release_lock_if_mine():
        pid, _ = _read_lock_info(lock_file)
        if pid in (0, my_pid):
            try:
                if os.path.exists(lock_file):
                    os.remove(lock_file)
            except OSError:
                pass

    try:
        for _cycle in range(5):
            _write_lock_info(lock_file, my_pid)

            last_seen = _read_pending_stamp(pending_file)
            time.sleep(1.5)
            for _ in range(2):
                cur = _read_pending_stamp(pending_file)
                if cur and cur != last_seen:
                    last_seen = cur
                    time.sleep(1.5)
                else:
                    break

            synced_stamp = _read_pending_stamp(pending_file)
            _write_lock_info(lock_file, my_pid)

            try:
                subprocess.run(
                    [sys.executable, "-m", "locrag", "index", "--path", ws, "--if-online"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=120,
                    check=False,
                    env=env,
                )
            except Exception:
                pass

            after_stamp = _read_pending_stamp(pending_file)
            if after_stamp and after_stamp != synced_stamp:
                continue

            if synced_stamp and _read_pending_stamp(pending_file) == synced_stamp:
                try:
                    if os.path.exists(pending_file):
                        os.remove(pending_file)
                except OSError:
                    pass

            _release_lock_if_mine()

            recheck_stamp = _read_pending_stamp(pending_file)
            if recheck_stamp and recheck_stamp != synced_stamp:
                try:
                    fd = os.open(lock_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                    os.close(fd)
                    _write_lock_info(lock_file, my_pid)
                    continue
                except FileExistsError:
                    break
            break
    finally:
        _release_lock_if_mine()


def main(argv: list[str] | None = None):
    args = argv if argv is not None else sys.argv[1:]
    mode = args[0] if args else ""
    if mode == "sync-worker":
        if len(args) >= 2:
            run_sync_worker(args[1])
        return

    fallback = {"decision": "allow"}
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
        if mode == "pre-read":
            if "tool_input" in payload or "hook_event_name" in payload:
                fallback = {}
            res = handle_pre_read(payload)
        elif mode == "post-write":
            fallback = {}
            res = handle_post_write(payload)
        else:
            res = fallback
    except Exception:
        res = fallback

    sys.stdout.write(json.dumps(res) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
