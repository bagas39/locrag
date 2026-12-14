# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""
Reproducible token-saving benchmark comparing raw file exploration vs locrag.
"""

import argparse
import math
import os
from pathlib import Path
import re
import sys
import tempfile

from .config import ProjectConfig
from .indexer import collect_project_files
from .search import run_get, run_outline, run_refs, run_scan, run_search
from .symbols import extract_symbols

try:
    import tiktoken  # type: ignore

    _ENC = tiktoken.get_encoding("cl100k_base")
except Exception:
    _ENC = None


def count_tokens(text: str) -> int:
    if _ENC is not None:
        return len(_ENC.encode(text))
    return max(1, math.ceil(len(text) / 4)) if text else 0


CODE_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".kt", ".java", ".php",
    ".go", ".rs", ".cs", ".dart", ".swift", ".rb", ".c", ".cpp", ".gd",
}
LOW_PRIORITY_PARTS = {
    "tests", "test", "__tests__", "spec", "docs", "doc",
    "examples", "example", "fixtures", "benchmarks", "bench",
}


def pick_targets(
    project_dir: Path,
    cfg: ProjectConfig | None = None,
    files: list[tuple[str, str]] | None = None,
) -> tuple[str, str, str, str]:
    """Select representative file, symbol, ref symbol, and query for any codebase."""
    cfg = cfg or ProjectConfig(str(project_dir))
    files = files if files is not None else collect_project_files(str(project_dir), cfg)
    if not files:
        raise RuntimeError(f"No indexable source files found in {project_dir}")

    tier1: list[tuple[int, str, str]] = []
    tier2: list[tuple[int, str, str]] = []
    tier3: list[tuple[int, str, str]] = []

    for abs_p, rel_p in files:
        if rel_p.startswith("skills/locrag/scripts/locrag/"):
            continue
        try:
            sz = os.path.getsize(abs_p)
        except OSError:
            continue
        ext = os.path.splitext(rel_p)[1].lower()
        parts = {p.lower() for p in rel_p.replace("\\", "/").split("/")[:-1]}
        if ext in CODE_EXTS and not (parts & LOW_PRIORITY_PARTS) and 1024 <= sz <= 262144:
            tier1.append((sz, abs_p, rel_p))
        elif ext in CODE_EXTS:
            tier2.append((sz, abs_p, rel_p))
        else:
            tier3.append((sz, abs_p, rel_p))

    best_file = None
    best_symbol = None
    best_ref_symbol = None
    best_lines = -1

    for tier in (tier1, tier2, tier3):
        tier.sort(key=lambda item: item[0], reverse=True)
        for _sz, abs_p, rel_p in tier[:30]:
            try:
                content = Path(abs_p).read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            lines = content.splitlines()
            syms = extract_symbols(content, rel_p, custom_rules=cfg.symbol_rules)
            func_syms = [
                s for s in syms
                if 8 <= (s["end_line"] - s["start_line"] + 1) <= 120 and s["depth"] <= 1
            ]
            if func_syms and len(lines) > best_lines:
                best_lines = len(lines)
                best_file = rel_p
                pub_syms = [
                    s for s in func_syms
                    if not s["name"].startswith("_") and len(s["name"]) >= 4
                ]
                candidates = pub_syms if pub_syms else func_syms
                candidates.sort(key=lambda s: abs((s["end_line"] - s["start_line"] + 1) - 35))
                best_symbol = candidates[0]["name"]

                containers = [
                    s for s in syms
                    if s["depth"] == 0 and not s["name"].startswith("_") and len(s["name"]) >= 5
                ]
                best_ref_symbol = containers[0]["name"] if containers else best_symbol
        if best_file is not None:
            break

    if best_file is None:
        _abs_p, best_file = max(files, key=lambda pair: os.path.getsize(pair[0]))
        best_symbol = ""

    if (project_dir / "src" / "locrag" / "search.py").is_file() and best_file.startswith("src/locrag/"):
        ref_symbol = "ProjectConfig"
        query_str = "cosine similarity vector fallback"
    else:
        ref_symbol = best_ref_symbol or best_symbol or Path(best_file).stem
        query_str = ref_symbol

    return best_file, best_symbol or "", ref_symbol, query_str


def run_benchmark(project_dir: Path) -> dict:
    project_dir = project_dir.resolve()
    old_no_stats = os.environ.get("LOCRAG_NO_STATS")
    os.environ["LOCRAG_NO_STATS"] = "1"
    try:
        return _run_benchmark_inner(project_dir)
    finally:
        if old_no_stats is None:
            os.environ.pop("LOCRAG_NO_STATS", None)
        else:
            os.environ["LOCRAG_NO_STATS"] = old_no_stats


def _run_benchmark_inner(project_dir: Path) -> dict:
    cfg = ProjectConfig(str(project_dir))
    files = collect_project_files(str(project_dir), cfg)
    has_synced_bundle = (
        (project_dir / "src" / "locrag").is_dir()
        and (project_dir / "skills" / "locrag" / "scripts" / "locrag").is_dir()
    )
    unique_files = (
        [(a, r) for a, r in files if not r.startswith("skills/locrag/scripts/locrag/")]
        if has_synced_bundle
        else files
    )
    scope_dir = "src" if has_synced_bundle else None
    target_file, target_symbol, ref_symbol, query_str = pick_targets(project_dir, cfg=cfg, files=unique_files)

    scenarios: list[dict] = []

    raw_orientation = "\n".join(rel for _, rel in unique_files) + "\n"
    for candidate in ("pyproject.toml", "package.json", "README.md"):
        p = project_dir / candidate
        if p.is_file():
            raw_orientation += p.read_text(encoding="utf-8", errors="replace") + "\n"
    if len(raw_orientation) > 50_000_000:
        raw_orientation = raw_orientation[:50_000_000]
    loc_scan = run_scan(str(project_dir))["text"]
    scenarios.append({
        "name": "1. Repo orientation",
        "baseline_desc": "File tree + root manifests",
        "locrag_desc": "`locrag scan`",
        "before_chars": len(raw_orientation),
        "after_chars": len(loc_scan),
        "before_tok": count_tokens(raw_orientation),
        "after_tok": count_tokens(loc_scan),
    })

    target_abs = project_dir / target_file
    raw_file_text = target_abs.read_text(encoding="utf-8", errors="replace")
    loc_outline = run_outline(str(project_dir), target=target_file)["text"]
    scenarios.append({
        "name": f"2. Map large module ({Path(target_file).name})",
        "baseline_desc": "Full `read_file`",
        "locrag_desc": "`locrag outline`",
        "before_chars": len(raw_file_text),
        "after_chars": len(loc_outline),
        "before_tok": count_tokens(raw_file_text),
        "after_tok": count_tokens(loc_outline),
    })

    if target_symbol:
        loc_get = run_get(str(project_dir), target_file, symbol=target_symbol, raw=True)["text"]
        scenarios.append({
            "name": f"3. Fetch `{target_symbol}` before edit",
            "baseline_desc": "Full `read_file`",
            "locrag_desc": "`locrag get --symbol --raw`",
            "before_chars": len(raw_file_text),
            "after_chars": len(loc_get),
            "before_tok": count_tokens(raw_file_text),
            "after_tok": count_tokens(loc_get),
        })

    scoped_files = (
        [(a, r) for a, r in unique_files if r == scope_dir or r.startswith(f"{scope_dir}/")]
        if scope_dir
        else unique_files
    )
    left = r"\b" if re.match(r"^\w", ref_symbol) else r"(?<!\w)"
    right = r"\b" if re.search(r"\w$", ref_symbol) else r"(?!\w)"
    ref_rx = re.compile(left + re.escape(ref_symbol) + right)

    ref_raw_parts: list[str] = []
    for abs_p, _rel_p in scoped_files:
        try:
            txt = Path(abs_p).read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if ref_rx.search(txt):
            ref_raw_parts.append(txt)
    raw_refs_text = "\n".join(ref_raw_parts)
    loc_refs = run_refs(str(project_dir), ref_symbol, sub_dir=scope_dir)["text"]
    refs_cmd_label = f"`locrag refs {ref_symbol} --dir {scope_dir}`" if scope_dir else "`locrag refs`"
    scenarios.append({
        "name": f"4. Trace callers (`{ref_symbol}`)",
        "baseline_desc": f"Read all {len(ref_raw_parts)} matching files",
        "locrag_desc": refs_cmd_label,
        "before_chars": len(raw_refs_text),
        "after_chars": len(loc_refs),
        "before_tok": count_tokens(raw_refs_text),
        "after_tok": count_tokens(loc_refs),
    })

    old_cfg_env = os.environ.get("LOCRAG_CONFIG_PATH")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_cfg = Path(tmp_dir) / "config.json"
        tmp_cfg.write_text('{"provider": "none"}\n', encoding="utf-8")
        os.environ["LOCRAG_CONFIG_PATH"] = str(tmp_cfg)
        try:
            search_res = run_search(
                str(project_dir),
                query_str,
                top_k=5,
                mode="keyword",
                sub_dir=scope_dir,
                compact=True,
            )
        finally:
            if old_cfg_env is None:
                os.environ.pop("LOCRAG_CONFIG_PATH", None)
            else:
                os.environ["LOCRAG_CONFIG_PATH"] = old_cfg_env

    matched_files = []
    for item in search_res["results"]:
        fp = item["meta"]["file_path"]
        if fp not in matched_files:
            matched_files.append(fp)
    raw_search_files = "\n".join(
        (project_dir / fp).read_text(encoding="utf-8", errors="replace")
        for fp in matched_files
        if (project_dir / fp).is_file()
    )
    loc_search = search_res["text"]
    search_cmd_label = f"`locrag search --compact --dir {scope_dir}`" if scope_dir else "`locrag search --compact`"
    scenarios.append({
        "name": "5. Locate implementation (`search --compact`)",
        "baseline_desc": f"Read top {len(matched_files)} candidate files",
        "locrag_desc": search_cmd_label,
        "before_chars": len(raw_search_files),
        "after_chars": len(loc_search),
        "before_tok": count_tokens(raw_search_files),
        "after_tok": count_tokens(loc_search),
    })

    total_before = sum(s["before_tok"] for s in scenarios)
    total_after = sum(s["after_tok"] for s in scenarios)
    return {
        "project": project_dir.name,
        "file_count": len(unique_files),
        "tokenizer": "cl100k_base (tiktoken)" if _ENC is not None else "ceil(chars / 4) approx",
        "scenarios": scenarios,
        "total_before_tok": total_before,
        "total_after_tok": total_after,
    }


def format_markdown(report: dict) -> str:
    lines = [
        f"Benchmark target: `{report['project']}` ({report['file_count']} source files) | Estimator: `{report['tokenizer']}`\n",
        "| Task | Raw File Reads | With `locrag` | Tokens Before | Tokens After | Saved |",
        "|---|---|---|---:|---:|---:|",
    ]
    for s in report["scenarios"]:
        saved = ((s["before_tok"] - s["after_tok"]) / s["before_tok"] * 100.0) if s["before_tok"] else 0.0
        lines.append(
            f"| {s['name']} | {s['baseline_desc']} | {s['locrag_desc']} | "
            f"{s['before_tok']:,} | {s['after_tok']:,} | {saved:.1f}% |"
        )
    tot_b = report["total_before_tok"]
    tot_a = report["total_after_tok"]
    tot_saved = ((tot_b - tot_a) / tot_b * 100.0) if tot_b else 0.0
    lines.append(
        f"| **Total across workflow** | - | - | **{tot_b:,}** | **{tot_a:,}** | **{tot_saved:.1f}%** |"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description="Measure raw file reads vs locrag token footprint.")
    parser.add_argument("--path", default=".", help="Repository path to benchmark (default: current directory)")
    args = parser.parse_args(argv)
    report = run_benchmark(Path(args.path))
    print(format_markdown(report))
