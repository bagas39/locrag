# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Semantic vector insights (dupes, similar, context) and SQLite symbol utilities (map, find)."""

import os
import re

from .config import ProjectConfig, validate_project_dir
from .db import CodebaseDatabase
from .indexer import collect_project_files, find_stale_files_fast, parse_exts_arg
from .search import LocRagError, _filter_path, run_search
from .stats import estimate_tokens, estimate_tokens_from_bytes, record_event
from .symbols import extract_symbols, find_owner_symbol
from .vectors import average_unit_vectors, cosine_similarities, is_zero_blob, pairwise_cosine_above


def _ranges_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return not (a_end < b_start or b_end < a_start)


def _preview_lines(content: str, start_line: int, limit: int = 2) -> list[str]:
    out: list[str] = []
    for offset, raw in enumerate(content.splitlines()):
        if not raw.strip() and offset > 0:
            continue
        out.append(f"  {start_line + offset:4d} | {raw[:110]}")
        if len(out) >= limit:
            break
    return out


def _file_sizes_sum(project_dir: str, rel_paths: set[str]) -> int:
    total = 0
    for rp in rel_paths:
        try:
            total += os.path.getsize(os.path.join(project_dir, rp))
        except OSError:
            pass
    return total


def _load_embedded_corpus(
    project_dir: str,
    exts: set[str] | None,
    sub_dir: str | None,
) -> tuple[ProjectConfig, list[dict], list[bytes], list[dict], list[bytes]]:
    cfg = ProjectConfig(project_dir)
    db_path = os.path.join(cfg.storage_dir, "codebase.db")
    if not os.path.isfile(db_path):
        raise LocRagError("No local index found. Run `locrag index --embed` first.")

    with CodebaseDatabase(db_path, read_only=True) as db:
        if not db.is_schema_current():
            raise LocRagError("Index schema is outdated. Run `locrag index --reindex --embed`.")
        all_meta, all_blobs = db.load_all_chunks(include_embeddings=True)

    if not all_meta or not all_blobs:
        raise LocRagError("Index database is empty. Run `locrag index --embed` first.")

    valid_all_meta: list[dict] = []
    valid_all_blobs: list[bytes] = []
    filt_meta: list[dict] = []
    filt_blobs: list[bytes] = []
    for m, blob in zip(all_meta, all_blobs):
        if is_zero_blob(blob):
            continue
        valid_all_meta.append(m)
        valid_all_blobs.append(blob)
        if _filter_path(m["file_path"], exts, sub_dir):
            filt_meta.append(m)
            filt_blobs.append(blob)

    if not valid_all_blobs:
        raise LocRagError(
            "No local vector embeddings stored yet (index is keyword-only). "
            "Run `locrag index --embed` with Ollama or LM Studio online."
        )
    if not filt_blobs:
        raise LocRagError("No embedded chunks match --ext / --dir filters.")
    return cfg, valid_all_meta, valid_all_blobs, filt_meta, filt_blobs


def run_dupes(
    project_dir: str,
    threshold: float = 0.85,
    top_k: int = 15,
    ext_arg: str | None = None,
    sub_dir: str | None = None,
    include_same_file: bool = False,
) -> dict:
    """Detect semantically near-duplicate code blocks across stored chunk vectors (0 extra Ollama calls)."""
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    exts = parse_exts_arg(ext_arg)
    cfg, _, _, filt_meta, filt_blobs = _load_embedded_corpus(project_dir, exts, sub_dir)
    eff_cfg = cfg.effective_global_config()

    # Skip trivial 1-3 line boilerplate chunks so results focus on real logic.
    cand_meta: list[dict] = []
    cand_blobs: list[bytes] = []
    for m, blob in zip(filt_meta, filt_blobs):
        non_empty = sum(1 for ln in m["content"].splitlines() if ln.strip())
        if non_empty >= 4:
            cand_meta.append(m)
            cand_blobs.append(blob)

    groups = None if include_same_file else [m["file_path"] for m in cand_meta]
    raw_pairs = pairwise_cosine_above(
        cand_blobs,
        threshold=threshold,
        max_pairs=max(top_k * 8, 80),
        group_ids=groups,
    )
    deduped: list[dict] = []
    seen_keys: set[tuple] = set()

    for idx_a, idx_b, score in raw_pairs:
        ma = cand_meta[idx_a]
        mb = cand_meta[idx_b]
        same_file = ma["file_path"] == mb["file_path"]
        if same_file:
            if not include_same_file:
                continue
            if _ranges_overlap(ma["start_line"], ma["end_line"], mb["start_line"], mb["end_line"]):
                continue

        sym_a = ma.get("symbol") or f"L{ma['start_line']}-{ma['end_line']}"
        sym_b = mb.get("symbol") or f"L{mb['start_line']}-{mb['end_line']}"
        key_a = (ma["file_path"], sym_a)
        key_b = (mb["file_path"], sym_b)
        canon = (key_a, key_b) if key_a <= key_b else (key_b, key_a)
        if canon in seen_keys:
            continue
        seen_keys.add(canon)
        deduped.append({"a": ma, "b": mb, "score": score})
        if len(deduped) >= top_k:
            break

    header = f"=== locrag dupes (threshold >= {threshold:.2f}, {len(cand_meta)} chunks scanned, $0.00 cloud) ==="
    if not deduped:
        text = f"{header}\n[OK] No semantic duplicate pairs found above {threshold:.2f}."
        return {"pairs": [], "text": text}

    lines_out = [header, ""]
    touched_files: set[str] = set()
    for idx, item in enumerate(deduped, 1):
        ma, mb, sc = item["a"], item["b"], item["score"]
        touched_files.add(ma["file_path"])
        touched_files.add(mb["file_path"])
        tag_a = f" [{ma['symbol']}]" if ma.get("symbol") else ""
        tag_b = f" [{mb['symbol']}]" if mb.get("symbol") else ""
        lines_out.append(
            f"[{idx}] Similarity: {sc:.3f} | {ma['file_path']}:{ma['start_line']}-{ma['end_line']}{tag_a} <-> "
            f"{mb['file_path']}:{mb['start_line']}-{mb['end_line']}{tag_b}"
        )
        lines_out.extend(_preview_lines(ma["content"], ma["start_line"], limit=2))
        lines_out.append("  ---")
        lines_out.extend(_preview_lines(mb["content"], mb["start_line"], limit=2))
        lines_out.append("")

    text = "\n".join(lines_out)
    base_tok = max(estimate_tokens(text), estimate_tokens_from_bytes(_file_sizes_sum(project_dir, touched_files)))
    record_event("dupes", base_tok, estimate_tokens(text), provider=eff_cfg.provider)
    return {"pairs": deduped, "text": text}


def _resolve_target_chunks(all_meta: list[dict], all_blobs: list[bytes], target: str) -> tuple[list[dict], list[bytes]]:
    file_hint = ""
    sym_or_lines = target.strip()
    if ":" in sym_or_lines:
        left, right = sym_or_lines.rsplit(":", 1)
        if not (len(left) == 1 and left.isalpha()):
            file_hint = left.replace("\\", "/").strip().lower()
            sym_or_lines = right.strip()

    line_match = re.match(r"^(\d+)(?:-(\d+))?$", sym_or_lines)
    matched_indices: list[int] = []

    def _file_matches(rel_path: str) -> bool:
        if not file_hint:
            return True
        rl = rel_path.lower()
        return rl == file_hint or rl.endswith("/" + file_hint) or os.path.basename(rl) == file_hint or file_hint in rl

    if line_match and file_hint:
        s_l = int(line_match.group(1))
        e_l = int(line_match.group(2) or line_match.group(1))
        for i, m in enumerate(all_meta):
            if _file_matches(m["file_path"]) and _ranges_overlap(m["start_line"], m["end_line"], s_l, e_l):
                matched_indices.append(i)
    else:
        ql = sym_or_lines.lower()
        exact: list[int] = []
        partial: list[int] = []
        for i, m in enumerate(all_meta):
            if not _file_matches(m["file_path"]):
                continue
            sym_l = (m.get("symbol") or "").lower()
            if not sym_l:
                continue
            short_l = sym_l.rsplit(".", 1)[-1]
            if sym_l == ql or short_l == ql:
                exact.append(i)
            elif ql in sym_l:
                partial.append(i)
        matched_indices = exact or partial

    if not matched_indices and file_hint and not sym_or_lines:
        matched_indices = [i for i, m in enumerate(all_meta) if _file_matches(m["file_path"])]

    if not matched_indices:
        raise LocRagError(
            f"Target '{target}' not found in embedded chunks. "
            "Pass `file.py:symbol`, `file.py:start-end`, or an indexed symbol name."
        )
    return [all_meta[i] for i in matched_indices], [all_blobs[i] for i in matched_indices]


def run_similar(
    project_dir: str,
    target: str,
    top_k: int = 5,
    ext_arg: str | None = None,
    sub_dir: str | None = None,
) -> dict:
    """Find code blocks semantically closest to a target symbol or file slice (0 extra Ollama calls)."""
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    exts = parse_exts_arg(ext_arg)
    cfg, all_meta, all_blobs, filt_meta, filt_blobs = _load_embedded_corpus(project_dir, exts, sub_dir)
    eff_cfg = cfg.effective_global_config()

    src_meta, src_blobs = _resolve_target_chunks(all_meta, all_blobs, target)
    query_vec = average_unit_vectors(src_blobs)
    if not query_vec:
        raise LocRagError(f"Unable to compute vector centroid for '{target}'.")

    scores = cosine_similarities(filt_blobs, query_vec)
    ranked_pos = sorted(range(len(filt_meta)), key=lambda i: -scores[i])

    matches: list[dict] = []
    seen_targets: set[tuple[str, str]] = set()
    for pos in ranked_pos:
        m = filt_meta[pos]
        if any(
            m["file_path"] == sm["file_path"]
            and (
                (m.get("symbol") and m.get("symbol") == sm.get("symbol"))
                or _ranges_overlap(m["start_line"], m["end_line"], sm["start_line"], sm["end_line"])
            )
            for sm in src_meta
        ):
            continue
        sym_key = (m["file_path"], m.get("symbol") or f"L{m['start_line']}")
        if sym_key in seen_targets:
            continue
        seen_targets.add(sym_key)
        matches.append({"meta": m, "score": float(scores[pos])})
        if len(matches) >= top_k:
            break

    src_desc = f"{src_meta[0]['file_path']}" + (f" [{src_meta[0]['symbol']}]" if src_meta[0].get("symbol") else "")
    lines_out = [f"=== locrag similar to: {src_desc} (0 Ollama calls, $0.00 cloud) ===", ""]
    if not matches:
        lines_out.append("[!] No similar code blocks found outside the target itself.")
        return {"matches": [], "text": "\n".join(lines_out)}

    touched_files = {m["meta"]["file_path"] for m in matches}
    for idx, item in enumerate(matches, 1):
        m = item["meta"]
        sym_tag = f" [{m['symbol']}]" if m.get("symbol") else ""
        lines_out.append(f"[{idx}] {m['file_path']}:{m['start_line']}-{m['end_line']}{sym_tag} (Cosine: {item['score']:.3f})")
        lines_out.extend(_preview_lines(m["content"], m["start_line"], limit=3))
        lines_out.append("")

    text = "\n".join(lines_out)
    base_tok = max(estimate_tokens(text), estimate_tokens_from_bytes(_file_sizes_sum(project_dir, touched_files)))
    record_event("similar", base_tok, estimate_tokens(text), provider=eff_cfg.provider)
    return {"matches": matches, "text": text}


def _collect_symbol_callers(
    project_dir: str,
    cfg: ProjectConfig,
    symbol_short_name: str,
    exts: set[str] | None,
    sub_dir: str | None,
    max_hits: int = 4,
) -> list[str]:
    rx = re.compile(r"\b" + re.escape(symbol_short_name) + r"\b")
    out: list[str] = []
    for abs_p, rel_p in collect_project_files(project_dir, cfg, exts=exts, sub_dir=sub_dir):
        try:
            with open(abs_p, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except Exception:
            continue
        if symbol_short_name not in content:
            continue
        lines = content.splitlines()
        syms = None
        for idx, line in enumerate(lines):
            line_no = idx + 1
            if not rx.search(line):
                continue
            if syms is None:
                syms = extract_symbols(content, rel_p, custom_rules=cfg.symbol_rules)
            owner = find_owner_symbol(syms, line_no)
            owner_tag = f" [{owner}]" if owner else ""
            out.append(f"  {rel_p}:{line_no}{owner_tag} | {line.strip()[:95]}")
            if len(out) >= max_hits:
                return out
    return out


def run_context(
    project_dir: str,
    task: str,
    top_k: int = 5,
    ext_arg: str | None = None,
    sub_dir: str | None = None,
    mode: str = "hybrid",
    max_refs: int = 8,
) -> dict:
    """Assemble a 1-shot investigation pack: top matches, file outlines, and cross-file callers."""
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    eff_cfg = cfg.effective_global_config()
    exts = parse_exts_arg(ext_arg)

    search_res = run_search(
        project_dir,
        task,
        top_k=top_k,
        mode=mode,
        ext_arg=ext_arg,
        sub_dir=sub_dir,
        compact=True,
        record_stats=False,
    )
    results = search_res["results"]
    if not results:
        return {"results": [], "text": f"=== locrag context ({search_res['mode'].upper()}) ===\n[!] No relevant code found."}

    out_lines = [
        f"=== locrag context ({search_res['mode'].upper()}) for: '{task}' ===",
        "",
        "## 1. Top Matches",
    ]
    matched_files: list[str] = []
    matched_symbols: list[str] = []
    for idx, item in enumerate(results, 1):
        m = item["meta"]
        fp = m["file_path"]
        if fp not in matched_files:
            matched_files.append(fp)
        sym = m.get("symbol") or ""
        if sym:
            short = sym.rsplit(".", 1)[-1].split(" ", 1)[0]
            if short and len(short) > 2 and short not in matched_symbols:
                matched_symbols.append(short)
        sym_tag = f" [{sym}]" if sym else ""
        score_str = (
            f"RRF: {item['final_score']:.4f} | Vec: {item['vector_score']:.3f}"
            if search_res["mode"] in ("hybrid", "vector")
            else f"Score: {item['final_score']:.4f}"
        )
        out_lines.append(f"[{idx}] {fp}:{m['start_line']}-{m['end_line']}{sym_tag} ({score_str})")
        out_lines.extend(_preview_lines(m["content"], m["start_line"], limit=2))

    out_lines.append("\n## 2. File Outlines (Matched Files)")
    for fp in matched_files[:3]:
        abs_p = os.path.join(project_dir, fp)
        try:
            with open(abs_p, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            syms = extract_symbols(content, fp, custom_rules=cfg.symbol_rules)
            total_l = len(content.splitlines())
            if syms:
                preview_syms = ", ".join(f"L{s['start_line']} {s['qualified_name']}" for s in syms[:10])
                more = f" (+{len(syms) - 10} more)" if len(syms) > 10 else ""
                out_lines.append(f"- {fp} ({total_l} lines): {preview_syms}{more}")
            else:
                out_lines.append(f"- {fp} ({total_l} lines)")
        except OSError:
            pass

    if matched_symbols and max_refs > 0:
        out_lines.append("\n## 3. Cross-File Callers")
        remaining = max_refs
        any_refs = False
        for sym in matched_symbols[:3]:
            if remaining <= 0:
                break
            hits = _collect_symbol_callers(project_dir, cfg, sym, exts, sub_dir, max_hits=min(4, remaining))
            if hits:
                any_refs = True
                out_lines.append(f"- {sym}:")
                out_lines.extend(hits)
                remaining -= len(hits)
        if not any_refs:
            out_lines.append("  (no callers matched)")

    text = "\n".join(out_lines)
    base_tok = max(estimate_tokens(text), estimate_tokens_from_bytes(_file_sizes_sum(project_dir, set(matched_files))))
    record_event("context", base_tok, estimate_tokens(text), provider=eff_cfg.provider)
    return {"results": results, "text": text}


def _load_symbols_from_db_or_disk(
    project_dir: str,
    cfg: ProjectConfig,
    exts: set[str] | None,
    sub_dir: str | None,
    name: str | None = None,
    kind: str | None = None,
) -> tuple[list[dict], list[str], str]:
    db_path = os.path.join(cfg.storage_dir, "codebase.db")
    if os.path.isfile(db_path):
        with CodebaseDatabase(db_path, read_only=True) as db:
            if db.is_schema_current():
                stale_list, deleted_paths, cfg_changed = find_stale_files_fast(project_dir, cfg, db)
                if not cfg_changed and not stale_list and not deleted_paths:
                    rows = db.query_symbols(name=name, kind=kind, sub_dir=sub_dir, exts=exts, limit=0)
                    file_records = [
                        fp for fp in sorted(db.get_all_file_records().keys())
                        if _filter_path(fp, exts, sub_dir)
                    ]
                    return rows, file_records, "sqlite"

    rows = []
    files = collect_project_files(project_dir, cfg, exts=exts, sub_dir=sub_dir)
    file_paths = [rel for _, rel in files]
    name_l = name.lower() if name else None
    kind_l = kind.lower() if kind else None
    for abs_p, rel_p in files:
        try:
            with open(abs_p, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except Exception:
            continue
        for s in extract_symbols(content, rel_p, custom_rules=cfg.symbol_rules):
            if kind_l and s["kind"].lower() != kind_l:
                continue
            if name_l and name_l not in s["name"].lower() and name_l not in s["qualified_name"].lower():
                continue
            rows.append({**s, "file_path": rel_p})
    return rows, file_paths, "disk"


def run_map(
    project_dir: str,
    sub_dir: str | None = None,
    ext_arg: str | None = None,
    max_files: int = 40,
    max_symbols_per_file: int = 12,
) -> dict:
    """Render a compact 1-screen repository symbol map (0-Ollama)."""
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    exts = parse_exts_arg(ext_arg)

    rows, file_paths, source = _load_symbols_from_db_or_disk(project_dir, cfg, exts, sub_dir)
    by_file: dict[str, list[dict]] = {}
    for r in rows:
        by_file.setdefault(r["file_path"], []).append(r)

    ordered_files = [fp for fp in file_paths if fp in by_file]
    if not ordered_files:
        ordered_files = sorted(by_file.keys())

    lines_out = [
        f"=== locrag map ({len(ordered_files)} files with symbols, source={source}) ===",
    ]
    if not ordered_files:
        lines_out.append("[!] No extracted symbols found matching the given filters.")
        return {"files": [], "text": "\n".join(lines_out)}

    shown_files = ordered_files[:max_files]
    for fp in shown_files:
        syms = by_file[fp]
        top_syms = [s for s in syms if s.get("depth", 0) <= 1][:max_symbols_per_file]
        if not top_syms:
            top_syms = syms[:max_symbols_per_file]
        sym_str = ", ".join(f"L{s['start_line']} {s['qualified_name']}" for s in top_syms)
        extra = f" (+{len(syms) - len(top_syms)} more)" if len(syms) > len(top_syms) else ""
        lines_out.append(f"- {fp}: {sym_str}{extra}")

    if len(ordered_files) > len(shown_files):
        lines_out.append(f"... ({len(ordered_files) - len(shown_files)} more files; narrow with --dir or --ext)")

    text = "\n".join(lines_out)
    base_tok = max(estimate_tokens(text), estimate_tokens_from_bytes(_file_sizes_sum(project_dir, set(shown_files))))
    record_event("map", base_tok, estimate_tokens(text))
    return {"files": shown_files, "text": text}


def run_find(
    project_dir: str,
    symbol: str,
    kind: str | None = None,
    sub_dir: str | None = None,
    ext_arg: str | None = None,
    limit: int = 30,
) -> dict:
    """Locate global symbol definitions across the codebase using SQLite symbols or disk scan."""
    validate_project_dir(project_dir)
    project_dir = os.path.abspath(project_dir)
    cfg = ProjectConfig(project_dir)
    exts = parse_exts_arg(ext_arg)

    rows, _, source = _load_symbols_from_db_or_disk(
        project_dir, cfg, exts, sub_dir, name=symbol, kind=kind
    )
    ql = symbol.strip().lower()

    def _rank_key(r: dict) -> tuple[int, str, int]:
        nl = r["name"].lower()
        qnl = r["qualified_name"].lower()
        if nl == ql or qnl == ql:
            tier = 0
        elif nl.startswith(ql) or qnl.startswith(ql):
            tier = 1
        else:
            tier = 2
        return (tier, r["file_path"], r["start_line"])

    ranked = sorted(rows, key=_rank_key)
    shown = ranked[:limit] if limit > 0 else ranked

    lines_out = [f"=== locrag find '{symbol}' ({len(shown)}/{len(ranked)} matches, source={source}) ==="]
    if not shown:
        lines_out.append("[!] No matching symbol definitions found.")
        return {"matches": [], "text": "\n".join(lines_out)}

    touched_files: set[str] = set()
    for r in shown:
        touched_files.add(r["file_path"])
        sig = r["signature"][:85]
        lines_out.append(
            f"{r['file_path']}:{r['start_line']}-{r['end_line']}  {r['kind']}  {r['qualified_name']} | {sig}"
        )
    if len(ranked) > len(shown):
        lines_out.append(f"... ({len(ranked) - len(shown)} more matches; increase --limit or filter with --dir)")

    text = "\n".join(lines_out)
    base_tok = max(estimate_tokens(text), estimate_tokens_from_bytes(_file_sizes_sum(project_dir, touched_files)))
    record_event("find", base_tok, estimate_tokens(text))
    return {"matches": shown, "text": text}
