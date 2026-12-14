# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Project file discovery, stale detection, repository scanning, and incremental indexing."""

from collections import Counter
import hashlib
import json
import os
import sys
import time

from .config import GlobalConfig, ProjectConfig
from .constants import DEFAULT_MAX_FILE_KB
from .db import CodebaseDatabase
from .embeddings import EmbeddingClient
from .symbols import build_chunk_embed_text, chunk_file, extract_symbols, get_compound_suffix, resolve_rule_for_file
from .vectors import pack_vector


def collect_project_files(
    project_dir: str,
    cfg: ProjectConfig,
    exts: set[str] | None = None,
    sub_dir: str | None = None,
    skip_reasons: Counter | None = None,
    skipped_dirs: list[str] | None = None,
) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    walk_root = project_dir
    norm_sub = sub_dir.replace("\\", "/").strip("/") if sub_dir else None
    if norm_sub:
        candidate = os.path.join(project_dir, norm_sub)
        if os.path.isdir(candidate):
            walk_root = candidate

    for root, dirs, files in os.walk(walk_root):
        kept_dirs = []
        for d in sorted(dirs):
            abs_d = os.path.join(root, d)
            rel_d = os.path.relpath(abs_d, project_dir).replace("\\", "/")
            if cfg.is_dir_excluded(rel_d, d):
                if skipped_dirs is not None and rel_d.count("/") <= 1:
                    skipped_dirs.append(rel_d)
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs

        for file in sorted(files):
            abs_path = os.path.join(root, file)
            rel_path = os.path.relpath(abs_path, project_dir).replace("\\", "/")
            if norm_sub and not (rel_path.lower() == norm_sub.lower() or rel_path.lower().startswith(norm_sub.lower() + "/")):
                continue
            if not cfg.is_file_included(abs_path, rel_path, skip_reasons=skip_reasons):
                continue
            if exts is not None:
                comp = get_compound_suffix(rel_path)
                _, simple = os.path.splitext(file.lower())
                if comp not in exts and simple not in exts:
                    continue
            found.append((abs_path, rel_path))
    return found


def parse_exts_arg(ext_arg: str | None) -> set[str] | None:
    if not ext_arg:
        return None
    exts = set()
    for part in ext_arg.split(","):
        p = part.strip().lower()
        if not p:
            continue
        if not p.startswith("."):
            p = "." + p
        exts.add(p)
    return exts or None


def resolve_target_files(
    project_dir: str,
    cfg: ProjectConfig,
    target: str | None,
    exts: set[str] | None = None,
) -> list[tuple[str, str]]:
    if not target:
        return collect_project_files(project_dir, cfg, exts=exts)

    norm = target.replace("\\", "/")
    direct = target if os.path.isabs(target) else os.path.join(project_dir, target)
    if os.path.isfile(direct):
        rel = os.path.relpath(os.path.abspath(direct), project_dir).replace("\\", "/")
        return [(os.path.abspath(direct), rel)]
    if os.path.isdir(direct):
        rel_dir = os.path.relpath(os.path.abspath(direct), project_dir).replace("\\", "/")
        return collect_project_files(project_dir, cfg, exts=exts, sub_dir=None if rel_dir == "." else rel_dir)

    all_files = collect_project_files(project_dir, cfg, exts=exts)
    nl = norm.lower().strip("/")

    exact_rel = [f for f in all_files if f[1].lower() == nl]
    if exact_rel:
        return exact_rel
    suffix_match = [f for f in all_files if f[1].lower().endswith("/" + nl)]
    if suffix_match:
        return suffix_match
    basename_match = [f for f in all_files if os.path.basename(f[1]).lower() == nl]
    if basename_match:
        return basename_match
    return [f for f in all_files if nl in f[1].lower()]


def find_stale_files_fast(
    project_dir: str,
    cfg: ProjectConfig,
    db: CodebaseDatabase,
) -> tuple[list[tuple[str, str]], set[str], bool]:
    cfg_changed = db.get_meta("config_hash") != cfg.config_hash
    found_files = collect_project_files(project_dir, cfg)
    records = db.get_all_file_records()
    current_paths = {rel for _, rel in found_files}
    deleted = set(records.keys()) - current_paths
    stale: list[tuple[str, str]] = []
    for abs_path, rel_path in found_files:
        try:
            st = os.stat(abs_path)
            rec = records.get(rel_path)
            if rec is None:
                if int(st.st_size) == 0:
                    continue
                stale.append((abs_path, rel_path))
            elif abs(float(st.st_mtime) - rec[1]) >= 1e-6 or int(st.st_size) != rec[2]:
                stale.append((abs_path, rel_path))
        except Exception:
            pass
    return stale, deleted, cfg_changed


def scan_project(project_dir: str, write_config: bool = False) -> dict:
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    skip_reasons: Counter = Counter()
    skipped_dirs: list[str] = []

    found_files = collect_project_files(
        project_dir,
        cfg,
        skip_reasons=skip_reasons,
        skipped_dirs=skipped_dirs,
    )

    root_markers = sorted(
        f for f in os.listdir(project_dir)
        if os.path.isfile(os.path.join(project_dir, f)) and not f.startswith(".")
    )[:15]

    dir_counts: Counter = Counter()
    ext_counts: Counter = Counter()
    ext_support: dict[str, str] = {}

    for _, rel_path in found_files:
        top = rel_path.split("/", 1)[0] if "/" in rel_path else "(root)"
        dir_counts[top] += 1
        suf = get_compound_suffix(rel_path) or "(no-ext)"
        ext_counts[suf] += 1
        if suf not in ext_support:
            _, mode_src = resolve_rule_for_file(rel_path, custom_rules=cfg.symbol_rules)
            ext_support[suf] = mode_src

    config_created = False
    if write_config and not cfg.exists:
        os.makedirs(os.path.dirname(cfg.config_path), exist_ok=True)
        template = {
            "respect_gitignore": True,
            "max_file_kb": DEFAULT_MAX_FILE_KB,
            "include_extensions": [],
            "exclude_extensions": [],
            "include_dirs": [],
            "exclude_dirs": [],
            "exclude_globs": [],
            "symbol_rules": {},
        }
        with open(cfg.config_path, "w", encoding="utf-8") as f:
            json.dump(template, f, indent=2)
            f.write("\n")
        config_created = True

    return {
        "project_dir": project_dir,
        "storage_dir": cfg.storage_dir,
        "config_path": cfg.config_path,
        "config_exists": cfg.exists,
        "config_created": config_created,
        "gitignore_rules": len(cfg.gitignore.rules) if cfg.gitignore else 0,
        "markers": root_markers,
        "folders": dir_counts.most_common(12),
        "ignored_dirs": sorted(set(skipped_dirs))[:10],
        "extensions": [(ext, cnt, ext_support.get(ext, "fallback")) for ext, cnt in ext_counts.most_common(10)],
        "total_files": len(found_files),
        "skip_reasons": skip_reasons.most_common(),
    }


def sync_index(
    project_dir: str,
    reindex: bool = False,
    quiet_if_clean: bool = False,
    label: str = "index",
    if_online: bool = False,
    ollama_retries: int = 24,
    keyword_only: bool = False,
    embed_only: bool = False,
    global_cfg: GlobalConfig | None = None,
    log_stream=None,
) -> tuple[CodebaseDatabase, int, list[str]]:
    """Incrementally sync Layer 1 (symbols + FTS5) and optionally backfill Layer 2 local embeddings."""
    log = log_stream if log_stream is not None else sys.stdout
    logs: list[str] = []

    def _emit(msg: str, err: bool = False):
        logs.append(msg)
        if log is not None:
            target = sys.stderr if err else log
            print(msg, file=target, flush=True)

    cfg = ProjectConfig(project_dir)
    eff_cfg = cfg.effective_global_config(global_cfg)
    use_vectors = (not keyword_only) and eff_cfg.provider != "none"
    desired_sig = "keyword-only" if not use_vectors else eff_cfg.embed_signature()

    db_path = os.path.join(cfg.storage_dir, "codebase.db")
    db = CodebaseDatabase(db_path)

    stored_cfg_hash = db.get_meta("config_hash")
    stored_embed_sig = db.get_meta("embed_signature")
    if stored_cfg_hash != cfg.config_hash:
        reindex = True
        if label == "auto" and stored_cfg_hash is not None:
            _emit("[Auto-sync] Project config or .gitignore changed; re-indexing...")
    elif stored_embed_sig is not None and stored_embed_sig != desired_sig and use_vectors:
        if stored_embed_sig != "keyword-only":
            db.clear_all_embeddings()
            if label == "auto":
                _emit(f"[Auto-sync] Embedding profile changed ({stored_embed_sig} -> {desired_sig}); updating vectors...")

    if not quiet_if_clean:
        _emit(f"[*] Scanning project: {project_dir}")
        _emit(f"[*] Index database  : {db_path}")

    found_files = collect_project_files(project_dir, cfg)
    existing_records = db.get_all_file_records()
    current_paths = {rel for _, rel in found_files}
    deleted_paths = set(existing_records.keys()) - current_paths

    to_index = []
    for abs_path, rel_path in found_files:
        try:
            st = os.stat(abs_path)
            mtime = float(st.st_mtime)
            size = int(st.st_size)
            rec = None if reindex else existing_records.get(rel_path)

            if not reindex and rec and abs(mtime - rec[1]) < 1e-6 and size == rec[2]:
                continue

            with open(abs_path, "rb") as f:
                content_bytes = f.read()
            file_hash = hashlib.sha256(content_bytes).hexdigest()

            if not reindex and rec and rec[0] == file_hash:
                db.update_file_stat(rel_path, mtime, size)
                continue

            content_str = content_bytes.decode("utf-8", errors="replace")
            to_index.append((rel_path, abs_path, file_hash, mtime, size, content_str))
        except Exception as exc:
            _emit(f"[!] Failed reading {rel_path}: {exc}", err=True)

    t0 = time.time()
    file_bundles = []
    empty_chunk_paths: list[str] = []
    for rel_path, _abs_path, file_hash, mtime, size, content_str in to_index:
        syms = extract_symbols(content_str, rel_path, custom_rules=cfg.symbol_rules)
        chunks = chunk_file(content_str, rel_path, symbols=syms, custom_rules=cfg.symbol_rules)
        if not chunks:
            empty_chunk_paths.append(rel_path)
            continue
        file_bundles.append((rel_path, file_hash, mtime, size, chunks, syms))

    all_to_delete = deleted_paths | (set(empty_chunk_paths) & set(existing_records.keys()))
    layer1_changed = len(file_bundles) + len(all_to_delete)

    if layer1_changed > 0:
        if file_bundles:
            if label == "auto":
                _emit(f"[Auto-sync] Updating {len(file_bundles)} files in Layer 1 (symbols + FTS5)...")
            else:
                _emit(f"[*] Updating Layer 1 for {len(file_bundles)} files (symbols + FTS5)...")
        for p in all_to_delete:
            db.delete_file(p)
        for idx, (rel_path, file_hash, mtime, size, chunks, syms) in enumerate(file_bundles, 1):
            db.insert_file(rel_path, file_hash, mtime, size, chunks, syms)
            if label != "auto":
                _emit(f"  [{idx}/{len(file_bundles)}] {rel_path} ({len(chunks)} chunks, {len(syms)} symbols)")

    db.set_meta("config_hash", cfg.config_hash)

    if not use_vectors:
        if embed_only:
            db.close()
            raise RuntimeError("Cannot run `locrag index --embed` while provider is 'none'. Run `locrag setup` first.")
        db.set_meta("embed_signature", "keyword-only")
        elapsed = time.time() - t0
        if not quiet_if_clean or layer1_changed > 0:
            files_cnt, chunks_cnt, sym_cnt = db.get_stats()
            if label != "auto":
                _emit(f"\n[OK] Indexed Layer 1 in {elapsed:.2f}s ({files_cnt} files, {chunks_cnt} chunks, {sym_cnt} symbols, 0 embeddings).")
        return db, layer1_changed, logs

    # Layer 2: lazy vector backfill for chunks missing embeddings.
    missing = db.get_chunks_missing_embeddings()
    if not missing:
        db.set_meta("embed_signature", desired_sig)
        if not quiet_if_clean:
            files_cnt, chunks_cnt, sym_cnt = db.get_stats()
            _emit(f"[OK] Index is up to date ({files_cnt} files, {chunks_cnt} chunks, {sym_cnt} symbols).")
        return db, layer1_changed, logs

    client = EmbeddingClient(eff_cfg)
    if if_online:
        if client.ping(timeout=0.5) is None:
            if db.get_meta("embed_signature") is None:
                db.set_meta("embed_signature", "keyword-only")
            if not quiet_if_clean:
                _emit(f"[i] Layer 1 synced; {len(missing)} chunks pending embeddings (provider offline).")
            return db, layer1_changed, logs
    elif not client.ensure_running(keep_alive=True, retries=ollama_retries, allow_wake=True):
        if embed_only:
            db.close()
            raise RuntimeError(f"Embedding provider offline ({eff_cfg.active_endpoint_label()}).")
        if db.get_meta("embed_signature") is None:
            db.set_meta("embed_signature", "keyword-only")
        if label != "auto" or not quiet_if_clean:
            _emit(
                f"[!] Embedding provider offline; Layer 1 (symbols + FTS5) saved. "
                f"{len(missing)} chunks pending embeddings (run `locrag index --embed` when ready)."
            )
        return db, layer1_changed, logs

    if label != "auto":
        _emit(f"[*] Embedding {len(missing)} chunks with {eff_cfg.active_endpoint_label()}...")
    embed_texts = [build_chunk_embed_text(c["file_path"], c["symbol"], c["content"]) for c in missing]
    try:
        embeddings = client.embed_batch(
            embed_texts,
            batch_size=16,
            keep_alive=not if_online,
            ollama_retries=ollama_retries,
            allow_wake=not if_online,
        )
    except RuntimeError as exc:
        if embed_only:
            db.close()
            raise
        if db.get_meta("embed_signature") is None:
            db.set_meta("embed_signature", "keyword-only")
        if label != "auto" or not quiet_if_clean:
            _emit(
                f"[!] {exc}; Layer 1 (symbols + FTS5) saved. "
                f"{len(missing)} chunks pending embeddings (run `locrag index --embed` when ready)."
            )
        return db, layer1_changed, logs

    updates = [(item["id"], pack_vector(vec)) for item, vec in zip(missing, embeddings)]
    db.update_chunk_embeddings(updates)
    db.set_meta("config_hash", cfg.config_hash)
    db.set_meta("embed_signature", desired_sig)
    if embeddings:
        db.set_meta("embed_dim", str(len(embeddings[0])))

    elapsed = time.time() - t0
    if label != "auto":
        files_cnt, chunks_cnt, sym_cnt = db.get_stats()
        _emit(f"\n[OK] Indexed in {elapsed:.2f}s ({files_cnt} files, {chunks_cnt} chunks, {sym_cnt} symbols).")
    return db, layer1_changed + len(updates), logs
