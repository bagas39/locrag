# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Local-only cumulative token-savings tracker (`~/.locrag/stats.json`)."""

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path


def get_stats_path() -> Path:
    explicit = os.environ.get("LOCRAG_STATS_PATH", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    home_override = os.environ.get("LOCRAG_HOME", "").strip()
    if home_override:
        return Path(home_override).expanduser() / ".locrag" / "stats.json"
    return Path.home() / ".locrag" / "stats.json"


def is_stats_disabled() -> bool:
    return os.environ.get("LOCRAG_NO_STATS", "").strip().lower() in ("1", "true", "yes")


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def estimate_tokens_from_bytes(num_bytes: int) -> int:
    if num_bytes <= 0:
        return 0
    return max(1, math.ceil(num_bytes / 4))


def _empty_stats() -> dict:
    return {
        "schema": 1,
        "total_queries": 0,
        "total_baseline_tokens": 0,
        "total_output_tokens": 0,
        "total_saved_tokens": 0,
        "local_embed_queries": 0,
        "by_command": {},
        "updated_at": "",
    }


def load_stats(path: Path | None = None) -> dict:
    target = path or get_stats_path()
    if not target.is_file():
        return _empty_stats()
    try:
        raw = json.loads(target.read_text(encoding="utf-8", errors="replace"))
        if not isinstance(raw, dict):
            return _empty_stats()
        base = _empty_stats()
        base.update({k: raw[k] for k in base if k in raw})
        if not isinstance(base.get("by_command"), dict):
            base["by_command"] = {}
        return base
    except Exception:
        return _empty_stats()


def reset_stats(path: Path | None = None) -> Path:
    target = path or get_stats_path()
    if target.is_file():
        target.unlink()
    return target


def record_event(
    command: str,
    baseline_tokens: int,
    output_tokens: int,
    provider: str = "none",
    path: Path | None = None,
) -> None:
    """Append local savings metrics without ever failing the primary command."""
    if is_stats_disabled():
        return
    try:
        b_tok = max(0, int(baseline_tokens))
        o_tok = max(0, int(output_tokens))
        eff_baseline = max(b_tok, o_tok)
        saved = max(0, eff_baseline - o_tok)

        target = path or get_stats_path()
        stats = load_stats(target)
        stats["total_queries"] += 1
        stats["total_baseline_tokens"] += eff_baseline
        stats["total_output_tokens"] += o_tok
        stats["total_saved_tokens"] += saved
        if provider in ("ollama", "ollama-wsl", "none") or provider.startswith("local:"):
            stats["local_embed_queries"] += 1

        by_cmd = stats["by_command"]
        entry = by_cmd.get(command)
        if not isinstance(entry, dict):
            entry = {"queries": 0, "baseline_tokens": 0, "output_tokens": 0, "saved_tokens": 0}
        entry["queries"] = int(entry.get("queries", 0)) + 1
        entry["baseline_tokens"] = int(entry.get("baseline_tokens", 0)) + eff_baseline
        entry["output_tokens"] = int(entry.get("output_tokens", 0)) + o_tok
        entry["saved_tokens"] = int(entry.get("saved_tokens", 0)) + saved
        by_cmd[command] = entry
        stats["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    except Exception:
        return


def format_stats_card(stats: dict, stats_path: Path | None = None) -> str:
    target = stats_path or get_stats_path()
    total_q = int(stats.get("total_queries", 0))
    if total_q == 0:
        return (
            "=== locrag stats (local savings) ===\n"
            f"Stats file : {target}\n"
            "No queries recorded yet. Run `locrag scan`, `outline`, `get`, `refs`, or `search` first."
        )

    base_tok = int(stats.get("total_baseline_tokens", 0))
    out_tok = int(stats.get("total_output_tokens", 0))
    saved_tok = int(stats.get("total_saved_tokens", 0))
    pct = (saved_tok / base_tok * 100.0) if base_tok > 0 else 0.0

    border = "+" + ("-" * 53) + "+"
    title = "|" + "locrag stats (local savings)".center(53) + "|"

    def _row(label: str, value: str) -> str:
        return f"| {label:<19}: {value:>30} |"

    lines = [
        border,
        title,
        border,
        _row("Queries recorded", f"{total_q:,}"),
        _row("Raw file baseline", f"{base_tok:,} tokens"),
        _row("Returned by locrag", f"{out_tok:,} tokens"),
        _row("Tokens saved", f"{saved_tok:,} ({pct:.1f}%)"),
        _row("Cloud embed cost", "$0.00 (local)"),
        border,
        "",
        "By command:",
        "  Command   Queries   Baseline     locrag      Saved",
    ]
    by_cmd = stats.get("by_command") or {}
    for cmd_name in ("scan", "outline", "get", "refs", "search"):
        if cmd_name not in by_cmd:
            continue
        item = by_cmd[cmd_name]
        q = int(item.get("queries", 0))
        b = int(item.get("baseline_tokens", 0))
        o = int(item.get("output_tokens", 0))
        s = int(item.get("saved_tokens", 0))
        lines.append(f"  {cmd_name:<8}  {q:>7,}  {b:>9,}  {o:>9,}  {s:>9,}")
    for cmd_name in sorted(by_cmd.keys()):
        if cmd_name in ("scan", "outline", "get", "refs", "search"):
            continue
        item = by_cmd[cmd_name]
        q = int(item.get("queries", 0))
        b = int(item.get("baseline_tokens", 0))
        o = int(item.get("output_tokens", 0))
        s = int(item.get("saved_tokens", 0))
        lines.append(f"  {cmd_name:<8}  {q:>7,}  {b:>9,}  {o:>9,}  {s:>9,}")

    lines.append(f"\nStored locally at: {target} (disable with LOCRAG_NO_STATS=1)")
    return "\n".join(lines)
