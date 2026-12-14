# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Core query, outline, slice retrieval, cross-file refs, Q&A, and status operations."""

import os
import re
import sys
import time

from .config import GlobalConfig, ProjectConfig, validate_project_dir
from .constants import RRF_K, SCHEMA_VERSION
from .db import CodebaseDatabase, is_code_identifier_token, tokenize_query
from .embeddings import EmbeddingClient
from .indexer import (
    collect_project_files,
    find_stale_files_fast,
    parse_exts_arg,
    resolve_target_files,
    scan_project,
    sync_index,
)
from .stats import estimate_tokens, estimate_tokens_from_bytes, record_event
from .symbols import chunk_file, extract_symbols, find_owner_symbol
from .vectors import cosine_similarities, has_numpy


class LocRagError(RuntimeError):
    """Domain error raised when a requested file, symbol, or provider fails."""


def _filter_path(rel_path: str, exts: set[str] | None, sub_dir: str | None) -> bool:
    if exts is not None:
        from .symbols import get_compound_suffix

        comp = get_compound_suffix(rel_path)
        _, simple = os.path.splitext(os.path.basename(rel_path).lower())
        if comp not in exts and simple not in exts:
            return False
    if sub_dir:
        ns = sub_dir.replace("\\", "/").strip("/").lower()
        rl = rel_path.lower()
        if not (rl == ns or rl.startswith(ns + "/")):
            return False
    return True


def _score_text_bm25_light(tokens: list[str], rel_path: str, symbol: str, content: str) -> float:
    if not tokens:
        return 0.0
    path_l = rel_path.lower()
    sym_l = symbol.lower()
    content_l = content.lower()
    score = 0.0
    matched_tokens = 0
    for t in tokens:
        tl = t.lower()
        c_cnt = content_l.count(tl)
        s_hit = 1 if tl in sym_l else 0
        p_hit = 1 if tl in path_l else 0
        if c_cnt > 0 or s_hit or p_hit:
            matched_tokens += 1
            score += min(c_cnt, 6) * 1.0 + s_hit * 2.5 + p_hit * 3.0
    if matched_tokens == 0:
        return 0.0
    return score * (1.0 + 0.5 * (matched_tokens / len(tokens)))


def format_scan_result(data: dict) -> str:
    lines = [
        f"=== Repo Scan: {data['project_dir']} ===",
        f"Storage  : {data['storage_dir']}",
        f"Config   : {'ACTIVE (' + os.path.basename(os.path.dirname(data['config_path'])) + '/config.json)' if data['config_exists'] else 'NONE (using universal fallback)'}",
        f"Gitignore: {'ACTIVE (' + str(data['gitignore_rules']) + ' rules)' if data['gitignore_rules'] else 'NONE'}",
        f"Markers  : {', '.join(data['markers']) if data['markers'] else '(none)'}",
    ]
    top_dirs = ", ".join(f"{d} ({c})" for d, c in data["folders"])
    lines.append(f"Folders  : {top_dirs if top_dirs else '(empty)'}")
    if data["ignored_dirs"]:
        lines.append(f"Ignored  : {', '.join(data['ignored_dirs'])}")
    ext_str = ", ".join(f"{ext} ({cnt} [{src}])" for ext, cnt, src in data["extensions"])
    lines.append(f"Text Exts: {ext_str if ext_str else '(none)'}")
    skip_summary = ", ".join(f"{k}={v}" for k, v in data["skip_reasons"])
    lines.append(
        f"Total    : {data['total_files']} active text files"
        + (f" | skipped: {skip_summary}" if skip_summary else "")
    )
    if data["config_created"]:
        lines.append(f"[OK] Created config template: {data['config_path']}")
    elif not data["config_exists"]:
        lines.append("Tip      : Run `locrag scan --write-config` to customize ignores or custom language rules.")
    return "\n".join(lines)


def run_scan(project_dir: str, write_config: bool = False) -> dict:
    validate_project_dir(project_dir)
    abs_root = os.path.abspath(project_dir)
    data = scan_project(project_dir, write_config=write_config)
    text = format_scan_result(data)
    manifest_bytes = 0
    for marker in ("pyproject.toml", "package.json", "README.md", "Cargo.toml", "go.mod"):
        mp = os.path.join(abs_root, marker)
        if os.path.isfile(mp):
            try:
                manifest_bytes += os.path.getsize(mp)
            except OSError:
                pass
    baseline_tok = max(estimate_tokens(text), (data["total_files"] * 8) + estimate_tokens_from_bytes(manifest_bytes))
    record_event("scan", baseline_tok, estimate_tokens(text))
    return {"data": data, "text": text}


def run_index(
    project_dir: str,
    reindex: bool = False,
    if_online: bool = False,
    keyword_only: bool = False,
    embed: bool = False,
    stream=None,
) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    logs: list[str] = []
    db, changed, logs = sync_index(
        project_dir,
        reindex=reindex,
        quiet_if_clean=False,
        label="index",
        if_online=if_online,
        keyword_only=keyword_only,
        embed_only=embed,
        log_stream=stream,
    )
    try:
        files_cnt, chunks_cnt, sym_cnt = db.get_stats()
    finally:
        db.close()
    return {
        "changed": changed,
        "files": files_cnt,
        "chunks": chunks_cnt,
        "symbols": sym_cnt,
        "text": "\n".join(logs),
    }


def format_search_results(
    ranked: list[dict],
    query: str,
    mode_label: str,
    compact: bool = False,
    full: bool = False,
    raw: bool = False,
    max_lines: int = 35,
    notes: list[str] | None = None,
) -> str:
    out: list[str] = []
    if notes and not raw:
        out.extend(notes)
    if not raw:
        out.append(f"\n=== locrag search ({mode_label}) for: '{query}' ===\n")
    if not ranked:
        out.append("[!] No matching results found.")
        return "\n".join(out)

    for idx, item in enumerate(ranked, 1):
        m = item["meta"]
        sym_tag = f" [{m['symbol']}]" if m.get("symbol") else ""
        if raw:
            out.append(m["content"].rstrip("\r\n"))
            if idx < len(ranked):
                out.append("")
            continue

        score_info = (
            f"RRF: {item['final_score']:.4f} | Vec: {item['vector_score']:.3f} | BM25: {item['bm25_score']:.3f}"
            if "HYBRID" in mode_label
            else f"Score: {item['final_score']:.4f}"
        )
        out.append(f"[{idx}] {m['file_path']}:{m['start_line']}-{m['end_line']}{sym_tag} ({score_info})")
        snippet_lines = m["content"].splitlines()
        if compact:
            shown = 0
            for i, line in enumerate(snippet_lines):
                if not line.strip() and i > 0:
                    continue
                out.append(f"  {m['start_line'] + i:4d} | {line}")
                shown += 1
                if shown >= 3:
                    break
            out.append("")
            continue

        out.append("```")
        cap = len(snippet_lines) if full or max_lines <= 0 else max_lines
        for i, line in enumerate(snippet_lines[:cap]):
            out.append(f"{m['start_line'] + i:4d} | {line}")
        if len(snippet_lines) > cap:
            out.append(f"     | ... ({len(snippet_lines) - cap} lines hidden; pass --full or use `locrag get`)")
        out.append("```\n")
    return "\n".join(out)


def _run_keyword_search(
    project_dir: str,
    cfg: ProjectConfig,
    db_path: str,
    query: str,
    top_k: int,
    exts: set[str] | None,
    sub_dir: str | None,
    no_sync: bool,
    notes: list[str],
) -> list[dict]:
    tokens = tokenize_query(query)
    tokens_low = [t.lower() for t in tokens]
    id_patterns = [
        re.compile(r"\b" + re.escape(t) + r"\b", re.IGNORECASE)
        for t in tokens
        if is_code_identifier_token(t)
    ]

    def _keyword_id_boost(rel_p: str, sym_name: str, content_str: str) -> float:
        boost = 0.0
        base_name = os.path.basename(rel_p)
        for rx in id_patterns:
            if rx.search(sym_name) or rx.search(base_name):
                boost += 0.15
            elif rx.search(content_str):
                boost += 0.07
        return min(boost, 0.45)

    stale_paths: set[str] = set()
    deleted_paths: set[str] = set()
    candidates: list[dict] = []
    disk_files_to_scan: list[tuple[str, str]] = []

    if os.path.exists(db_path):
        with CodebaseDatabase(db_path, read_only=True) as db:
            if not db.is_schema_current():
                disk_files_to_scan = collect_project_files(project_dir, cfg, exts=exts, sub_dir=sub_dir)
            else:
                cfg_changed = False
                if not no_sync:
                    stale_list, deleted_paths, cfg_changed = find_stale_files_fast(project_dir, cfg, db)
                    stale_paths = {rel for _, rel in stale_list}
                    if stale_list:
                        notes.append(f"[Keyword] Using index + {len(stale_list)} updated files from disk.")
                else:
                    stale_list = []

                if cfg_changed:
                    disk_files_to_scan = collect_project_files(project_dir, cfg, exts=exts, sub_dir=sub_dir)
                else:
                    fts_rows = db.search_keyword(
                        query,
                        limit=max(top_k * 8, 50),
                        exts=exts,
                        sub_dir=sub_dir,
                    )
                    valid_fts = [
                        r for r in fts_rows
                        if r["file_path"] not in stale_paths
                        and r["file_path"] not in deleted_paths
                        and _filter_path(r["file_path"], exts, sub_dir)
                    ]
                    and_rows = [r for r in valid_fts if r.get("is_and")]
                    or_rows = [r for r in valid_fts if not r.get("is_and")]

                    for group_rows, floor in ((and_rows, 2.0), (or_rows, 0.5)):
                        total_g = max(len(group_rows), 1)
                        for g_idx, r in enumerate(group_rows):
                            rp = r["file_path"]
                            sym = r["symbol"] or ""
                            content_str = r["content"]
                            base = floor + (1.0 - (g_idx / total_g))
                            final_sc = base + _keyword_id_boost(rp, sym, content_str)
                            candidates.append({
                                "meta": {
                                    "id": r["rowid"],
                                    "file_path": rp,
                                    "start_line": r["start_line"],
                                    "end_line": r["end_line"],
                                    "symbol": sym,
                                    "content": content_str,
                                },
                                "vector_score": 0.0,
                                "bm25_score": final_sc,
                                "final_score": final_sc,
                            })

                    if not candidates and not stale_list:
                        all_meta, _ = db.load_all_chunks(include_embeddings=False)
                        for m in all_meta:
                            rp = m["file_path"]
                            if rp in deleted_paths or not _filter_path(rp, exts, sub_dir):
                                continue
                            sc = _score_text_bm25_light(tokens, rp, m["symbol"], m["content"])
                            if sc > 0:
                                combined = f"{rp} {m['symbol']} {m['content']}".lower()
                                is_and_disk = (len(tokens_low) <= 1) or all(t in combined for t in tokens_low)
                                base = (2.0 if is_and_disk else 0.5) + (sc / (sc + 10.0))
                                final_sc = base + _keyword_id_boost(rp, m["symbol"], m["content"])
                                candidates.append({
                                    "meta": m,
                                    "vector_score": 0.0,
                                    "bm25_score": final_sc,
                                    "final_score": final_sc,
                                })

                    disk_files_to_scan = stale_list
    else:
        disk_files_to_scan = collect_project_files(project_dir, cfg, exts=exts, sub_dir=sub_dir)

    for abs_p, rel_p in disk_files_to_scan:
        if not _filter_path(rel_p, exts, sub_dir):
            continue
        try:
            with open(abs_p, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            for c in chunk_file(text, rel_p, custom_rules=cfg.symbol_rules):
                sym = c.get("symbol", "")
                content_str = c["content"]
                sc = _score_text_bm25_light(tokens, rel_p, sym, content_str)
                if sc > 0:
                    combined = f"{rel_p} {sym} {content_str}".lower()
                    is_and_disk = (len(tokens_low) <= 1) or all(t in combined for t in tokens_low)
                    base = (2.0 if is_and_disk else 0.5) + (sc / (sc + 10.0))
                    final_sc = base + _keyword_id_boost(rel_p, sym, content_str)
                    candidates.append({
                        "meta": {
                            "id": -1,
                            "file_path": rel_p,
                            "start_line": c["start_line"],
                            "end_line": c["end_line"],
                            "symbol": sym,
                            "content": content_str,
                        },
                        "vector_score": 0.0,
                        "bm25_score": final_sc,
                        "final_score": final_sc,
                    })
        except Exception:
            pass

    return sorted(candidates, key=lambda x: x["final_score"], reverse=True)[:top_k]


def _record_search_stats(project_dir: str, ranked: list[dict], text: str, provider: str):
    seen_files: set[str] = set()
    baseline_bytes = 0
    for item in ranked:
        fp = (item.get("meta") or {}).get("file_path") or ""
        if not fp or fp in seen_files:
            continue
        seen_files.add(fp)
        abs_p = os.path.join(project_dir, fp)
        try:
            baseline_bytes += os.path.getsize(abs_p)
        except OSError:
            pass
    out_tok = estimate_tokens(text)
    base_tok = max(out_tok, estimate_tokens_from_bytes(baseline_bytes))
    record_event("search", base_tok, out_tok, provider=provider)


def run_search(
    project_dir: str,
    query: str,
    top_k: int = 5,
    mode: str = "hybrid",
    ext_arg: str | None = None,
    sub_dir: str | None = None,
    compact: bool = False,
    full: bool = False,
    raw: bool = False,
    max_lines: int = 35,
    no_sync: bool = False,
    record_stats: bool = True,
) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    eff_cfg = cfg.effective_global_config()
    exts = parse_exts_arg(ext_arg)
    db_path = os.path.join(cfg.storage_dir, "codebase.db")
    notes: list[str] = []

    if mode == "keyword" or eff_cfg.provider == "none":
        ranked = _run_keyword_search(
            project_dir, cfg, db_path, query, top_k, exts, sub_dir, no_sync, notes
        )
        text = format_search_results(
            ranked, query, "KEYWORD", compact=compact, full=full, raw=raw, max_lines=max_lines, notes=notes
        )
        if record_stats:
            _record_search_stats(project_dir, ranked, text, eff_cfg.provider)
        return {"results": ranked, "mode": "keyword", "text": text}

    db: CodebaseDatabase | None = None
    try:
        try:
            need_sync = False
            need_reindex = False
            if not os.path.exists(db_path):
                notes.append("[Auto-sync] Building initial local index...")
                need_sync = True
            else:
                with CodebaseDatabase(db_path, read_only=True) as ro_db:
                    if not ro_db.is_schema_current():
                        need_sync = True
                        need_reindex = True
                    elif not no_sync:
                        stale_list, deleted_paths, cfg_changed = find_stale_files_fast(project_dir, cfg, ro_db)
                        sig_changed = ro_db.get_meta("embed_signature") not in (None, eff_cfg.embed_signature())
                        if stale_list or deleted_paths or cfg_changed or sig_changed:
                            need_sync = True
                            need_reindex = cfg_changed or sig_changed

            if need_sync:
                db, _, sync_logs = sync_index(
                    project_dir,
                    reindex=need_reindex,
                    quiet_if_clean=True,
                    label="auto",
                    ollama_retries=20,
                    global_cfg=eff_cfg,
                    log_stream=None,
                )
                notes.extend(sync_logs)
            else:
                db = CodebaseDatabase(db_path, read_only=True)
        except RuntimeError as exc:
            notes.append(f"[!] Embedding provider offline ({exc}); switching to keyword mode (0 latency).")
            ranked = _run_keyword_search(
                project_dir, cfg, db_path, query, top_k, exts, sub_dir, no_sync, notes
            )
            text = format_search_results(
                ranked, query, "KEYWORD", compact=compact, full=full, raw=raw, max_lines=max_lines, notes=notes
            )
            if record_stats:
                _record_search_stats(project_dir, ranked, text, "none")
            return {"results": ranked, "mode": "keyword", "text": text}

        meta, blobs = db.load_all_chunks(include_embeddings=True)
        if not meta or blobs is None:
            return {"results": [], "mode": mode, "text": "[!] Index database is empty."}

        filtered_indices = [i for i, m in enumerate(meta) if _filter_path(m["file_path"], exts, sub_dir)]
        if not filtered_indices:
            return {
                "results": [],
                "mode": mode,
                "text": "[!] No indexed files match --ext / --dir filters.",
            }

        sub_meta = [meta[i] for i in filtered_indices]
        sub_blobs = [blobs[i] for i in filtered_indices]

        if not any(sub_blobs):
            notes.append("[!] Index contains keyword-only chunks; running keyword search.")
            db.close()
            db = None
            ranked = _run_keyword_search(
                project_dir, cfg, db_path, query, top_k, exts, sub_dir, no_sync, notes
            )
            text = format_search_results(
                ranked, query, "KEYWORD", compact=compact, full=full, raw=raw, max_lines=max_lines, notes=notes
            )
            if record_stats:
                _record_search_stats(project_dir, ranked, text, "none")
            return {"results": ranked, "mode": "keyword", "text": text}

        client = EmbeddingClient(eff_cfg)
        try:
            query_vec = client.embed_one(query, keep_alive=False, ollama_retries=20, is_query=True)
        except RuntimeError as exc:
            db.close()
            db = None
            notes.append(f"[!] Embedding provider offline ({exc}); switching to keyword mode (0 latency).")
            ranked = _run_keyword_search(
                project_dir, cfg, db_path, query, top_k, exts, sub_dir, no_sync, notes
            )
            text = format_search_results(
                ranked, query, "KEYWORD", compact=compact, full=full, raw=raw, max_lines=max_lines, notes=notes
            )
            if record_stats:
                _record_search_stats(project_dir, ranked, text, "none")
            return {"results": ranked, "mode": "keyword", "text": text}

        sim_scores = cosine_similarities(sub_blobs, query_vec)
        vec_order = sorted(range(len(sub_meta)), key=lambda i: -sim_scores[i])

        vec_ranks: dict[int, int] = {}
        chunk_items: dict[int, dict] = {}
        for rank_idx, pos in enumerate(vec_order, 1):
            m = sub_meta[pos]
            cid = m["id"]
            v_score = float(sim_scores[pos])
            vec_ranks[cid] = rank_idx
            chunk_items[cid] = {
                "meta": m,
                "vector_score": v_score,
                "bm25_score": 0.0,
                "final_score": v_score,
            }

        if mode == "hybrid":
            fts_results = db.search_keyword(
                query,
                limit=max(top_k * 12, 80),
                exts=exts,
                sub_dir=sub_dir,
            )
            bm25_ranks: dict[int, int] = {}
            bm25_norm: dict[int, float] = {}
            filtered_fts = [r for r in fts_results if r["rowid"] in chunk_items]
            if filtered_fts:
                total_fts = len(filtered_fts)
                for rank_idx, r in enumerate(filtered_fts, 1):
                    cid = r["rowid"]
                    bm25_ranks[cid] = rank_idx
                    bm25_norm[cid] = 1.0 - ((rank_idx - 1) / max(total_fts - 1, 1)) if total_fts > 1 else 1.0

            tokens = tokenize_query(query)
            tokens_low = [t.lower() for t in tokens]
            id_patterns = [
                re.compile(r"\b" + re.escape(t) + r"\b", re.IGNORECASE)
                for t in tokens
                if is_code_identifier_token(t)
            ]

            for cid, data in chunk_items.items():
                v_rrf = 0.55 / (RRF_K + vec_ranks[cid])
                if cid in bm25_ranks:
                    b_rrf = 0.45 / (RRF_K + bm25_ranks[cid])
                    data["bm25_score"] = bm25_norm[cid]
                else:
                    b_rrf = 0.0
                m = data["meta"]
                boost = 0.0
                base_name = os.path.basename(m["file_path"])
                sym_name = m["symbol"]
                content_str = m["content"]
                for rx in id_patterns:
                    if rx.search(sym_name) or rx.search(base_name):
                        boost += 0.015
                    elif rx.search(content_str):
                        boost += 0.008
                if len(tokens_low) >= 2:
                    combined_low = (m["file_path"] + " " + sym_name + " " + content_str).lower()
                    if all(t in combined_low for t in tokens_low):
                        boost += 0.004
                data["final_score"] = v_rrf + b_rrf + boost

        ranked = sorted(chunk_items.values(), key=lambda x: x["final_score"], reverse=True)[:top_k]
        text = format_search_results(
            ranked, query, mode.upper(), compact=compact, full=full, raw=raw, max_lines=max_lines, notes=notes
        )
        if record_stats:
            _record_search_stats(project_dir, ranked, text, eff_cfg.provider)
        return {"results": ranked, "mode": mode, "text": text}
    finally:
        if db is not None:
            db.close()


def run_outline(
    project_dir: str,
    target: str | None = None,
    ext_arg: str | None = None,
    include_props: bool = False,
) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    exts = parse_exts_arg(ext_arg)
    files = resolve_target_files(project_dir, cfg, target, exts=exts)
    if not files:
        raise LocRagError(f"No files matched target: '{target or '.'}'")

    lines_out: list[str] = []
    file_entries: list[dict] = []
    baseline_chars = 0
    for abs_path, rel_path in files:
        try:
            with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except Exception as exc:
            lines_out.append(f"[!] Failed reading {rel_path}: {exc}")
            continue

        baseline_chars += len(content)
        total_lines = len(content.splitlines())
        syms = extract_symbols(content, rel_path, include_props=include_props, custom_rules=cfg.symbol_rules)
        file_entries.append({"file_path": rel_path, "total_lines": total_lines, "symbols": syms})
        lines_out.append(f"=== {rel_path} ({total_lines} lines) ===")
        if not syms:
            lines_out.append("  (no symbols matched; use `locrag get` with --symbol or --lines)")
            continue
        for s in syms:
            indent = "  " * min(s["depth"], 4)
            sig = s["signature"]
            if len(sig) > 100:
                sig = sig[:97] + "..."
            has_kw = (
                sig.startswith(("#", "@", "<", "["))
                or bool(re.search(rf"\b{re.escape(s['kind'])}\b", sig, re.IGNORECASE))
                or bool(
                    re.search(
                        r"\b(class|interface|object|enum|record|trait|struct|impl|fun|def|function|type|val|var|const|func|fn|CREATE)\b",
                        sig,
                        re.IGNORECASE,
                    )
                )
            )
            prefix_kind = "" if has_kw else f"{s['kind']} "
            lines_out.append(f"L{s['start_line']}-{s['end_line']}  {indent}{prefix_kind}{sig}")

    text = "\n".join(lines_out)
    record_event("outline", estimate_tokens_from_bytes(baseline_chars), estimate_tokens(text))
    return {"files": file_entries, "text": text}


def _merge_line_ranges(hits: list[int], ctx: int, total_lines: int) -> list[tuple[int, int, str]]:
    merged: list[tuple[int, int]] = []
    for ln in hits:
        s = max(1, ln - ctx)
        e = min(total_lines, ln + ctx)
        if merged and s <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return [(s, e, "Word-match fallback") for s, e in merged[:8]]


def run_get(
    project_dir: str,
    target: str,
    symbol: str | None = None,
    symbols: list[str] | None = None,
    lines_arg: str | None = None,
    raw: bool = False,
    context: int = 0,
    max_lines: int = 250,
    show_all: bool = False,
) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)

    if lines_arg is None and ":" in target:
        base_part, line_part = target.rsplit(":", 1)
        if re.match(r"^\d+(-\d+)?$", line_part.strip()):
            target = base_part
            lines_arg = line_part.strip()

    matches = resolve_target_files(project_dir, cfg, target)
    if not matches:
        raise LocRagError(f"File not found: '{target}'")
    if len(matches) > 1:
        listed = "\n".join(f"  - {rel}" for _, rel in matches[:10])
        raise LocRagError(f"Target '{target}' matched multiple files; pass a more specific path:\n{listed}")

    abs_path, rel_path = matches[0]
    with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()
    all_lines = content.splitlines()
    total_lines = len(all_lines)

    ranges: list[tuple[int, int, str]] = []
    used_fallback = False

    requested_symbols = [s.strip() for s in (symbols or []) if s and s.strip()]
    if symbol and symbol.strip() and symbol.strip() not in requested_symbols:
        requested_symbols.insert(0, symbol.strip())

    if lines_arg:
        m = re.match(r"^(\d+)(?:-(\d+))?$", lines_arg.strip())
        if not m:
            raise LocRagError(f"Invalid --lines format '{lines_arg}'; expected START-END or LINE (e.g. 120-165).")
        s = max(1, int(m.group(1)) - context)
        e = min(total_lines, int(m.group(2) or m.group(1)) + context)
        ranges.append((s, e, ""))
    elif requested_symbols:
        syms = extract_symbols(content, rel_path, include_props=True, custom_rules=cfg.symbol_rules)
        seen_spans: set[tuple[int, int]] = set()
        for req_sym in requested_symbols:
            ql = req_sym.lower()
            exact = [s for s in syms if s["name"].lower() == ql or s["qualified_name"].lower() == ql]
            matched_syms = exact if exact else [s for s in syms if ql in s["qualified_name"].lower() or ql in s["name"].lower()]
            if matched_syms:
                for s in matched_syms:
                    s_l = max(1, s["start_line"] - context)
                    e_l = min(total_lines, s["end_line"] + context)
                    if (s_l, e_l) not in seen_spans:
                        seen_spans.add((s_l, e_l))
                        ranges.append((s_l, e_l, s["qualified_name"]))
            elif len(requested_symbols) == 1:
                word_rx = re.compile(r"\b" + re.escape(req_sym) + r"\b", re.IGNORECASE)
                hits = [idx + 1 for idx, line in enumerate(all_lines) if word_rx.search(line)]
                if not hits:
                    hits = [idx + 1 for idx, line in enumerate(all_lines) if ql in line.lower()]
                if not hits:
                    raise LocRagError(f"Symbol or text '{req_sym}' not found in {rel_path}.")
                used_fallback = True
                ranges = _merge_line_ranges(hits, max(context, 12), total_lines)
            else:
                raise LocRagError(f"Symbol '{req_sym}' not found in {rel_path}.")
    else:
        ranges.append((1, total_lines, ""))

    effective_max = 0 if (show_all or max_lines <= 0) else max_lines
    out_lines: list[str] = []

    for idx_r, (s_l, e_l, sym_label) in enumerate(ranges):
        span = e_l - s_l + 1
        if effective_max > 0 and span > effective_max and lines_arg is None and not used_fallback:
            syms_inside = [
                s for s in extract_symbols(content, rel_path, include_props=False, custom_rules=cfg.symbol_rules)
                if s["start_line"] >= s_l and s["end_line"] <= e_l and s["start_line"] > s_l
            ]
            label_str = f" [{sym_label}]" if sym_label else ""
            out_lines.append(f"=== {rel_path}:{s_l}-{e_l}{label_str} ({span} lines exceeds limit {effective_max}) ===")
            preview_end = min(e_l, s_l + 24)
            for ln in range(s_l, preview_end + 1):
                out_lines.append(all_lines[ln - 1] if raw else f"{ln:4d} | {all_lines[ln - 1]}")
            out_lines.append(f"... ({span - 25} lines hidden to save tokens)")
            if syms_inside:
                out_lines.append("\nSub-symbols inside this block:")
                for sub in syms_inside[:30]:
                    out_lines.append(f"  L{sub['start_line']}-{sub['end_line']}  {sub['kind']} {sub['signature'][:90]}")
                first_method = syms_inside[0]["name"]
                out_lines.append(
                    f'\nTip: fetch a specific method with `locrag get "{rel_path}" --symbol {first_method}` or pass `--all`.'
                )
            else:
                out_lines.append(f"\nTip: use `--lines {s_l}-{min(e_l, s_l + 150)}` or pass `--all`.")
            continue

        if not raw:
            tag = f" [{sym_label}]" if sym_label else ""
            out_lines.append(f"=== {rel_path}:{s_l}-{e_l}{tag} ===")
        for ln in range(s_l, e_l + 1):
            out_lines.append(all_lines[ln - 1] if raw else f"{ln:4d} | {all_lines[ln - 1]}")
        if raw and idx_r < len(ranges) - 1:
            out_lines.append("")

    text = "\n".join(out_lines)
    record_event("get", estimate_tokens(content), estimate_tokens(text))
    return {"file_path": rel_path, "ranges": ranges, "text": text}


def run_refs(
    project_dir: str,
    symbol: str,
    ext_arg: str | None = None,
    sub_dir: str | None = None,
    context: int = 0,
    limit: int = 30,
    substring: bool = False,
) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    exts = parse_exts_arg(ext_arg)
    files = collect_project_files(project_dir, cfg, exts=exts, sub_dir=sub_dir)
    if substring:
        pattern = re.compile(re.escape(symbol))
    else:
        left = r"\b" if re.match(r"^\w", symbol) else r"(?<!\w)"
        right = r"\b" if re.search(r"\w$", symbol) else r"(?!\w)"
        pattern = re.compile(left + re.escape(symbol) + right)

    total_matches = 0
    shown_matches = 0
    matched_files = 0
    matched_chars = 0
    matches_out: list[dict] = []
    lines_out = [f"=== References to '{symbol}' in {project_dir} ===\n"]

    for abs_path, rel_path in files:
        try:
            with open(abs_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except Exception:
            continue

        if not pattern.search(content):
            continue

        lines = content.splitlines()
        file_hits = [idx + 1 for idx, line in enumerate(lines) if pattern.search(line)]
        if not file_hits:
            continue

        matched_files += 1
        matched_chars += len(content)
        syms = extract_symbols(content, rel_path, custom_rules=cfg.symbol_rules)

        for ln in file_hits:
            total_matches += 1
            if limit > 0 and shown_matches >= limit:
                continue
            shown_matches += 1
            owner = find_owner_symbol(syms, ln)
            owner_tag = f" [in {owner}]" if owner else ""
            matches_out.append({
                "file_path": rel_path,
                "line": ln,
                "owner": owner,
                "text": lines[ln - 1].strip(),
            })
            if context <= 0:
                lines_out.append(f"{rel_path}:{ln}{owner_tag}: {lines[ln - 1].strip()}")
            else:
                lines_out.append(f"{rel_path}:{ln}{owner_tag}")
                c_start = max(1, ln - context)
                c_end = min(len(lines), ln + context)
                for cl in range(c_start, c_end + 1):
                    marker = ">" if cl == ln else " "
                    lines_out.append(f"  {marker}{cl:4d} | {lines[cl - 1]}")
                lines_out.append("")

    if total_matches == 0:
        lines_out.append(f"[!] No references found for '{symbol}'.")
    else:
        trunc_note = (
            f" (showing top {shown_matches}; pass --limit 0 for all)"
            if (limit > 0 and total_matches > shown_matches)
            else ""
        )
        lines_out.append(f"\nTotal: {total_matches} occurrences across {matched_files} files{trunc_note}.")

    text = "\n".join(lines_out)
    record_event("refs", estimate_tokens_from_bytes(matched_chars), estimate_tokens(text))
    return {
        "total": total_matches,
        "files": matched_files,
        "matches": matches_out,
        "text": text,
    }


def run_ask(project_dir: str, question: str, model: str | None = None, top_k: int = 4) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    eff_cfg = cfg.effective_global_config()

    search_res = run_search(project_dir, question, top_k=top_k, mode="hybrid", compact=False, max_lines=35)
    results = search_res["results"]
    if not results:
        return {"answer": "", "text": "[!] No relevant context found."}

    context_blocks: list[str] = []
    for idx, r in enumerate(results, 1):
        m = r["meta"]
        sym = f" | Symbol: {m['symbol']}" if m.get("symbol") else ""
        context_blocks.append(
            f"--- Snippet [{idx}] from {m['file_path']} (Lines {m['start_line']}-{m['end_line']}{sym}) ---\n"
            f"{m['content']}"
        )
    context_str = "\n\n".join(context_blocks)

    prompt = (
        "You are a precise code assistant for this repository. Answer the user's question "
        "based strictly on the retrieved code snippets below, citing file paths and line numbers.\n\n"
        f"REPOSITORY CONTEXT:\n{context_str}\n\n"
        f"QUESTION:\n{question}\n\n"
        "ANSWER:"
    )

    client = EmbeddingClient(eff_cfg)
    t0 = time.time()
    answer, used_model = client.generate_answer(prompt, model=model)
    elapsed = time.time() - t0
    out_text = (
        search_res["text"]
        + f"\n[*] Prompted local model ({used_model}) in {elapsed:.2f}s\n\n"
        + f"=== Answer ({used_model}) ===\n\n{answer}\n"
    )
    return {"answer": answer, "model": used_model, "text": out_text}


def run_status(project_dir: str, wake: bool = False) -> dict:
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    eff_cfg = cfg.effective_global_config()
    db_path = os.path.join(cfg.storage_dir, "codebase.db")
    client = EmbeddingClient(eff_cfg)

    lines_out = [
        f"Project Path : {project_dir}",
        f"Database Path: {db_path}" + (" (legacy .rag fallback)" if cfg.is_legacy_storage else ""),
        f"Project Cfg  : {'ACTIVE (' + os.path.relpath(cfg.config_path, project_dir).replace(os.sep, '/') + ')' if cfg.exists else 'Universal default (.gitignore + binary skip)'}",
        f"Provider     : {eff_cfg.active_endpoint_label()}",
        f"Vector Engine: {'NumPy accelerated' if has_numpy() else 'Pure Python (install `locrag[fast]` for NumPy)'}",
    ]

    if eff_cfg.provider == "none":
        lines_out.append("Provider Stat: DISABLED (Zero-Ollama mode: scan/outline/get/refs/keyword ready at 0 latency)")
    else:
        models = client.ping(timeout=0.6)
        if models is None and wake:
            client.ensure_running(keep_alive=False, retries=24)
            models = client.ping(timeout=1.5)

        if models is not None:
            preview = ", ".join(models[:8]) + ("..." if len(models) > 8 else "")
            lines_out.append(f"Provider Stat: ONLINE (models: {preview or 'none listed'})")
        elif wake:
            lines_out.append("Provider Stat: OFFLINE (scan/outline/get/refs/keyword remain ready at 0 latency)")
        else:
            lines_out.append("Provider Stat: OFFLINE/SLEEP (run `locrag status --wake` or use 0-latency keyword/symbol tools)")

    if os.path.exists(db_path):
        size_kb = os.path.getsize(db_path) / 1024
        with CodebaseDatabase(db_path, read_only=True) as db:
            if not db.is_schema_current():
                lines_out.append(
                    f"Index Status : MIGRATION NEEDED (old schema, {size_kb:.1f} KB; run `locrag index --reindex`)"
                )
            else:
                files_cnt, chunks_cnt, sym_cnt = db.get_stats()
                stale_list, deleted_paths, cfg_changed = find_stale_files_fast(project_dir, cfg, db)
                stale_cnt = len(stale_list) + len(deleted_paths)
                total_vecs, non_zero_vecs = db.count_vector_stats()
                stored_sig = db.get_meta("embed_signature") or "unknown"
                notes = []
                if cfg_changed:
                    notes.append("config changed (sync needed)")
                if stale_cnt > 0:
                    notes.append(f"STALE: {stale_cnt} files")
                if stored_sig == "keyword-only" or (total_vecs > 0 and non_zero_vecs == 0):
                    if eff_cfg.provider == "none":
                        notes.append("keyword-only index (0 embeddings)")
                    else:
                        notes.append(f"Layer 1 ready ({total_vecs} chunks pending embeddings; run `locrag index --embed`)")
                elif non_zero_vecs < total_vecs:
                    notes.append(f"{total_vecs - non_zero_vecs} chunks pending embeddings (run `locrag index --embed`)")
                sync_note = ", " + ", ".join(notes) if notes else ", up to date"
                lines_out.append(
                    f"Index Status : READY (Schema v{SCHEMA_VERSION}, {files_cnt} files, {chunks_cnt} chunks, {sym_cnt} symbols, {size_kb:.1f} KB{sync_note})"
                )
    else:
        lines_out.append("Index Status : NOT BUILT (run `locrag index` or use live scan/outline/get/refs)")

    return {"db_exists": os.path.exists(db_path), "text": "\n".join(lines_out)}
