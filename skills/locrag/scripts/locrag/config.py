# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Global and per-project configuration, ignore matching, and storage path resolution."""

from collections import Counter
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import re
import sys

from .constants import (
    BASE_EXCLUDE_GLOBS,
    BASE_IGNORE_DIRS,
    BINARY_EXTENSIONS,
    DEFAULT_MAX_FILE_KB,
    DEFAULT_OLLAMA_EMBED_MODEL,
    DEFAULT_OLLAMA_URL,
    DEFAULT_OPENAI_BASE_URL,
    DEFAULT_OPENAI_EMBED_MODEL,
    DEFAULT_OPENAI_KEY_ENV,
    EMBED_FORMAT_VERSION,
    VALID_PROVIDERS,
)
from .symbols import get_compound_suffix


def get_global_config_path() -> Path:
    explicit = os.environ.get("LOCRAG_CONFIG_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    home_override = os.environ.get("LOCRAG_HOME", "").strip()
    if home_override:
        return Path(home_override).expanduser() / ".locrag" / "config.json"
    return Path.home() / ".locrag" / "config.json"


class GlobalConfig:
    """User-level embedding and provider configuration stored in ~/.locrag/config.json."""

    def __init__(
        self,
        provider: str = "ollama",
        ollama_url: str = DEFAULT_OLLAMA_URL,
        wsl_distro: str = "",
        embed_model: str = DEFAULT_OLLAMA_EMBED_MODEL,
        llm_model: str = "",
        openai_base_url: str = DEFAULT_OPENAI_BASE_URL,
        openai_api_key_env: str = DEFAULT_OPENAI_KEY_ENV,
        openai_embed_model: str = DEFAULT_OPENAI_EMBED_MODEL,
    ):
        self.provider = provider if provider in VALID_PROVIDERS else "ollama"
        self.ollama_url = (ollama_url or DEFAULT_OLLAMA_URL).rstrip("/")
        self.wsl_distro = (wsl_distro or "").strip()
        self.embed_model = (embed_model or DEFAULT_OLLAMA_EMBED_MODEL).strip()
        self.llm_model = (llm_model or "").strip()
        self.openai_base_url = (openai_base_url or DEFAULT_OPENAI_BASE_URL).rstrip("/")
        self.openai_api_key_env = (openai_api_key_env or DEFAULT_OPENAI_KEY_ENV).strip()
        self.openai_embed_model = (openai_embed_model or DEFAULT_OPENAI_EMBED_MODEL).strip()

    @classmethod
    def load(cls) -> "GlobalConfig":
        data: dict = {}
        cfg_path = get_global_config_path()
        if cfg_path.is_file():
            try:
                raw = json.loads(cfg_path.read_text(encoding="utf-8-sig", errors="replace"))
                if isinstance(raw, dict):
                    data = raw
            except Exception as exc:
                print(f"[!] Warning: invalid global config {cfg_path} ({exc}); using defaults.", file=sys.stderr)

        provider = os.environ.get("LOCRAG_PROVIDER", data.get("provider", "ollama")).strip().lower()
        if provider not in VALID_PROVIDERS:
            provider = "ollama"

        ollama_url = (
            os.environ.get("LOCRAG_OLLAMA_URL")
            or os.environ.get("OLLAMA_HOST_URL")
            or data.get("ollama_url")
            or DEFAULT_OLLAMA_URL
        ).strip()

        wsl_distro = (os.environ.get("LOCRAG_WSL_DISTRO") or data.get("wsl_distro") or "").strip()
        embed_model = (
            os.environ.get("LOCRAG_EMBED_MODEL")
            or data.get("embed_model")
            or DEFAULT_OLLAMA_EMBED_MODEL
        ).strip()
        llm_model = (os.environ.get("LOCRAG_LLM_MODEL") or data.get("llm_model") or "").strip()
        openai_base_url = (
            os.environ.get("LOCRAG_OPENAI_BASE_URL")
            or data.get("openai_base_url")
            or DEFAULT_OPENAI_BASE_URL
        ).strip()
        openai_api_key_env = (
            os.environ.get("LOCRAG_OPENAI_API_KEY_ENV")
            or data.get("openai_api_key_env")
            or DEFAULT_OPENAI_KEY_ENV
        ).strip()
        openai_embed_model = (
            os.environ.get("LOCRAG_OPENAI_EMBED_MODEL")
            or data.get("openai_embed_model")
            or DEFAULT_OPENAI_EMBED_MODEL
        ).strip()

        return cls(
            provider=provider,
            ollama_url=ollama_url,
            wsl_distro=wsl_distro,
            embed_model=embed_model,
            llm_model=llm_model,
            openai_base_url=openai_base_url,
            openai_api_key_env=openai_api_key_env,
            openai_embed_model=openai_embed_model,
        )

    def to_dict(self) -> dict:
        return {
            "provider": self.provider,
            "ollama_url": self.ollama_url,
            "wsl_distro": self.wsl_distro,
            "embed_model": self.embed_model,
            "llm_model": self.llm_model,
            "openai_base_url": self.openai_base_url,
            "openai_api_key_env": self.openai_api_key_env,
            "openai_embed_model": self.openai_embed_model,
        }

    def save(self, path: Path | None = None) -> Path:
        target = path or get_global_config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        return target

    def active_embed_model(self) -> str:
        if self.provider == "openai-compat":
            return self.openai_embed_model
        if self.provider == "none":
            return ""
        return self.embed_model

    def embed_signature(self) -> str:
        if self.provider == "none":
            return "none"
        return f"{self.provider}:{self.active_embed_model()}:{EMBED_FORMAT_VERSION}"

    def active_endpoint_label(self) -> str:
        if self.provider == "none":
            return "disabled (zero-Ollama keyword/symbol mode)"
        if self.provider == "openai-compat":
            return f"{self.openai_base_url} (model={self.openai_embed_model})"
        if self.provider == "ollama-wsl":
            distro = self.wsl_distro or "default"
            return f"{self.ollama_url} via WSL ({distro}, model={self.embed_model})"
        return f"{self.ollama_url} (model={self.embed_model})"


def resolve_storage_dir(project_dir: str, create_default: bool = False) -> tuple[str, bool]:
    """Resolve `<project>/.locrag`, falling back to legacy `<project>/.rag` when present."""
    root = Path(project_dir).resolve()
    modern = root / ".locrag"
    legacy = root / ".rag"
    if modern.is_dir():
        return str(modern), False
    if (legacy / "codebase.db").is_file() or (legacy / "config.json").is_file():
        return str(legacy), True
    if create_default:
        modern.mkdir(parents=True, exist_ok=True)
    return str(modern), False


def validate_project_dir(project_dir: str):
    """Reject indexing the user home directory or filesystem root across OSes."""
    resolved = Path(project_dir).expanduser().resolve()
    home = Path.home().resolve()
    fs_root = Path(resolved.anchor).resolve() if resolved.anchor else resolved
    if resolved == home or resolved == fs_root:
        print(
            f"\n[!] SAFETY GUARD: '{resolved}' is the user home directory or filesystem root.",
            file=sys.stderr,
        )
        print('[!] Change into a project folder or pass --path "<project_dir>".\n', file=sys.stderr)
        sys.exit(1)


def _gitignore_pattern_to_regex(pat: str, anchored: bool) -> re.Pattern:
    i = 0
    n = len(pat)
    parts = []
    while i < n:
        if pat[i : i + 3] == "**/":
            parts.append("(?:.*/)?")
            i += 3
            continue
        if pat[i : i + 2] == "**":
            parts.append(".*")
            i += 2
            continue
        ch = pat[i]
        if ch == "*":
            parts.append("[^/]*")
        elif ch == "?":
            parts.append("[^/]")
        elif ch == "[":
            j = pat.find("]", i + 1)
            if j != -1:
                inner = pat[i + 1 : j]
                if inner.startswith("!"):
                    inner = "^" + inner[1:]
                parts.append(f"[{inner}]")
                i = j + 1
                continue
            parts.append(r"\[")
        else:
            parts.append(re.escape(ch))
        i += 1
    body = "".join(parts)
    if anchored or "/" in pat:
        return re.compile(rf"^{body}$")
    return re.compile(rf"(?:^|/){body}$")


class GitignoreMatcher:
    def __init__(self, gitignore_paths: str | list[str] | tuple[str, ...]):
        self.rules: list[tuple[bool, bool, re.Pattern]] = []
        paths = [gitignore_paths] if isinstance(gitignore_paths, str) else list(gitignore_paths)
        for gitignore_path in paths:
            if not gitignore_path or not os.path.isfile(gitignore_path):
                continue
            try:
                with open(gitignore_path, "r", encoding="utf-8", errors="replace") as f:
                    for raw in f:
                        line = raw.rstrip("\r\n")
                        stripped = line.strip()
                        if not stripped or stripped.startswith("#"):
                            continue
                        negated = stripped.startswith("!")
                        if negated:
                            stripped = stripped[1:]
                        dir_only = stripped.endswith("/")
                        if dir_only:
                            stripped = stripped.rstrip("/")
                        anchored = stripped.startswith("/")
                        if anchored:
                            stripped = stripped.lstrip("/")
                        if not stripped:
                            continue
                        try:
                            rx = _gitignore_pattern_to_regex(stripped, anchored)
                            self.rules.append((negated, dir_only, rx))
                        except re.error:
                            continue
            except Exception:
                pass

    def is_ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        if not self.rules:
            return False
        norm = rel_path.replace("\\", "/").strip("/")
        ignored = False
        for negated, dir_only, rx in self.rules:
            if dir_only and not is_dir:
                parts = norm.split("/")[:-1]
                cur = ""
                matched_parent = False
                for p in parts:
                    cur = f"{cur}/{p}" if cur else p
                    if rx.search(cur):
                        matched_parent = True
                        break
                if matched_parent:
                    ignored = not negated
                continue
            if rx.search(norm):
                ignored = not negated
        return ignored


def _is_binary_file(abs_path: str, exclude_exts: set[str]) -> bool:
    ext = os.path.splitext(abs_path)[1].lower()
    if ext in exclude_exts:
        return True
    try:
        with open(abs_path, "rb") as f:
            sample = f.read(4096)
        if b"\x00" in sample:
            return True
    except Exception:
        return True
    return False


class ProjectConfig:
    """Per-project indexing, ignore, and optional embedding settings."""

    def __init__(self, project_dir: str):
        self.project_dir = os.path.abspath(project_dir)
        self.storage_dir, self.is_legacy_storage = resolve_storage_dir(self.project_dir)
        self.config_path = os.path.join(self.storage_dir, "config.json")
        self.gitignore_path = os.path.join(self.project_dir, ".gitignore")
        self.git_exclude_path = os.path.join(self.project_dir, ".git", "info", "exclude")
        self.exists = os.path.isfile(self.config_path)

        raw_cfg: dict = {}
        raw_cfg_bytes = b""
        if self.exists:
            try:
                with open(self.config_path, "rb") as f:
                    raw_cfg_bytes = f.read()
                parsed = json.loads(raw_cfg_bytes.decode("utf-8", errors="replace"))
                if isinstance(parsed, dict):
                    raw_cfg = parsed
            except Exception as exc:
                rel_cfg = os.path.relpath(self.config_path, self.project_dir).replace("\\", "/")
                print(f"[!] Warning: invalid {rel_cfg} ({exc}); using defaults.", file=sys.stderr)
                raw_cfg = {}

        replace_defaults = bool(raw_cfg.get("replace_defaults", False))

        inc_ext = raw_cfg.get("include_extensions")
        if isinstance(inc_ext, list) and len(inc_ext) > 0:
            self.include_extensions = {
                (e if e.startswith(".") else "." + e).lower()
                for e in inc_ext
                if isinstance(e, str) and e.strip()
            }
        else:
            self.include_extensions = None

        exc_ext = {
            (e if e.startswith(".") else "." + e).lower()
            for e in raw_cfg.get("exclude_extensions", [])
            if isinstance(e, str) and e.strip()
        }
        self.exclude_extensions = exc_ext if replace_defaults else (BINARY_EXTENSIONS | exc_ext)

        inc_dirs = raw_cfg.get("include_dirs")
        self.include_dirs = (
            [d.replace("\\", "/").strip("/") for d in inc_dirs if isinstance(d, str) and d.strip()]
            if isinstance(inc_dirs, list) and len(inc_dirs) > 0
            else None
        )

        user_exc_dirs = {
            d.replace("\\", "/").strip("/")
            for d in raw_cfg.get("exclude_dirs", [])
            if isinstance(d, str) and d.strip()
        }
        all_exc_dirs = user_exc_dirs if replace_defaults else (BASE_IGNORE_DIRS | user_exc_dirs)
        self.exclude_dir_names = {d.lower() for d in all_exc_dirs if "/" not in d}
        self.exclude_dir_paths = {d.lower() for d in all_exc_dirs if "/" in d}

        user_globs = [g for g in raw_cfg.get("exclude_globs", []) if isinstance(g, str) and g.strip()]
        self.exclude_globs = user_globs if replace_defaults else (BASE_EXCLUDE_GLOBS + user_globs)

        self.respect_gitignore = bool(raw_cfg.get("respect_gitignore", True))
        self.max_file_kb = int(raw_cfg.get("max_file_kb", DEFAULT_MAX_FILE_KB))
        self.symbol_rules = raw_cfg.get("symbol_rules", {}) if isinstance(raw_cfg.get("symbol_rules"), dict) else {}
        self.embedding_overrides = raw_cfg.get("embedding", {}) if isinstance(raw_cfg.get("embedding"), dict) else {}

        ignore_files = [self.gitignore_path, self.git_exclude_path]
        self.gitignore = GitignoreMatcher(ignore_files) if self.respect_gitignore else None
        gi_bytes = b""
        if self.respect_gitignore:
            chunks = []
            for ignore_file in ignore_files:
                if os.path.isfile(ignore_file):
                    try:
                        with open(ignore_file, "rb") as f:
                            chunks.append(f.read())
                    except Exception:
                        pass
            gi_bytes = b"|".join(chunks)
        self.config_hash = hashlib.sha256(raw_cfg_bytes + b"|" + gi_bytes).hexdigest()

    def effective_global_config(self, base: GlobalConfig | None = None) -> GlobalConfig:
        g = base or GlobalConfig.load()
        if not self.embedding_overrides:
            return g
        ov = self.embedding_overrides
        provider = str(ov.get("provider", g.provider)).strip().lower()
        return GlobalConfig(
            provider=provider if provider in VALID_PROVIDERS else g.provider,
            ollama_url=str(ov.get("ollama_url", g.ollama_url)).strip(),
            wsl_distro=str(ov.get("wsl_distro", g.wsl_distro)).strip(),
            embed_model=str(ov.get("embed_model", g.embed_model)).strip(),
            llm_model=str(ov.get("llm_model", g.llm_model)).strip(),
            openai_base_url=str(ov.get("openai_base_url", g.openai_base_url)).strip(),
            openai_api_key_env=str(ov.get("openai_api_key_env", g.openai_api_key_env)).strip(),
            openai_embed_model=str(ov.get("openai_embed_model", g.openai_embed_model)).strip(),
        )

    def is_dir_excluded(self, rel_dir: str, dir_name: str) -> bool:
        dl = dir_name.lower()
        rl = rel_dir.replace("\\", "/").strip("/").lower()
        if dir_name.startswith(".") and dir_name not in {".github"}:
            return True
        if dl in self.exclude_dir_names or rl in self.exclude_dir_paths:
            return True
        if self.gitignore and self.gitignore.is_ignored(rl, is_dir=True):
            return True
        return False

    def is_file_included(self, abs_path: str, rel_path: str, skip_reasons: Counter | None = None) -> bool:
        norm = rel_path.replace("\\", "/")
        base = os.path.basename(norm)
        low_norm = norm.lower()

        if self.include_dirs is not None:
            if not any(low_norm == d.lower() or low_norm.startswith(d.lower() + "/") for d in self.include_dirs):
                if skip_reasons is not None:
                    skip_reasons["outside_include_dirs"] += 1
                return False

        if self.gitignore and self.gitignore.is_ignored(norm, is_dir=False):
            if skip_reasons is not None:
                skip_reasons["gitignore"] += 1
            return False

        for pat in self.exclude_globs:
            if fnmatch.fnmatch(base.lower(), pat.lower()) or fnmatch.fnmatch(low_norm, pat.lower()):
                if skip_reasons is not None:
                    skip_reasons["lock_or_glob"] += 1
                return False

        comp_ext = get_compound_suffix(norm)
        _, simple_ext = os.path.splitext(base.lower())

        if self.include_extensions is not None:
            if comp_ext not in self.include_extensions and simple_ext not in self.include_extensions:
                if skip_reasons is not None:
                    skip_reasons["ext_filtered"] += 1
                return False

        try:
            size_bytes = os.path.getsize(abs_path)
            if self.max_file_kb > 0 and size_bytes > self.max_file_kb * 1024:
                if skip_reasons is not None:
                    skip_reasons["too_large"] += 1
                return False
        except Exception:
            return False

        if _is_binary_file(abs_path, self.exclude_extensions):
            if skip_reasons is not None:
                skip_reasons["binary"] += 1
            return False

        return True
