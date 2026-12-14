# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Command-line interface for locrag."""

import argparse
from pathlib import Path
import sys

from . import __version__
from .benchmark import format_markdown as format_bench_markdown, run_benchmark
from .constants import VALID_PROVIDERS
from .hooks import main as hooks_main
from .insights import run_context, run_dupes, run_find, run_map, run_similar
from .mcp_server import main as mcp_main
from .search import (
    LocRagError,
    run_ask,
    run_get,
    run_index,
    run_outline,
    run_refs,
    run_scan,
    run_search,
    run_status,
)
from .setup_wizard import run_setup
from .stats import format_stats_card, load_stats, reset_stats


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="locrag",
        description="Local Codebase RAG for AI coding agents (zero required dependencies).",
    )
    parser.add_argument("-V", "--version", action="version", version=f"locrag {__version__}")
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    p_scan = subparsers.add_parser("scan", help="Profile repository folders, extensions, and symbol rules (0 embeddings)")
    p_scan.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_scan.add_argument("--write-config", action="store_true", help="Write starter .locrag/config.json if absent")

    p_index = subparsers.add_parser("index", help="Build or incrementally update the local SQLite index")
    p_index.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_index.add_argument("--reindex", action="store_true", help="Force full re-index of all files")
    p_index.add_argument("--if-online", action="store_true", help="Backfill embeddings only if provider is already online")
    p_index.add_argument("--keyword-only", action="store_true", help="Index Layer 1 symbols and FTS5 tokens with 0 embeddings")
    p_index.add_argument("--embed", action="store_true", help="Require provider and backfill missing Layer 2 embeddings")

    p_search = subparsers.add_parser("search", help="Search codebase via hybrid RRF or zero-Ollama keyword mode")
    p_search.add_argument("query", help="Search query text")
    p_search.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_search.add_argument("--top", type=int, default=5, help="Maximum results to return (default: 5)")
    p_search.add_argument("--mode", choices=["hybrid", "vector", "keyword"], default="hybrid", help="Retrieval mode")
    p_search.add_argument("--ext", default=None, help="Comma-separated extension filter (e.g. .py,.ts)")
    p_search.add_argument("--dir", default=None, help="Subdirectory prefix filter (e.g. src/locrag)")
    p_search.add_argument("--compact", action="store_true", help="Print location, symbol, and 3-line preview only")
    p_search.add_argument("--full", action="store_true", help="Print complete chunk contents")
    p_search.add_argument("--raw", action="store_true", help="Print raw text without line numbers")
    p_search.add_argument("--max-lines", type=int, default=35, help="Preview line cap per snippet (default: 35)")
    p_search.add_argument("--no-sync", action="store_true", help="Skip stale-file check before querying")

    p_outline = subparsers.add_parser("outline", help="Print symbol outline and line ranges directly from disk")
    p_outline.add_argument("target", nargs="?", default=None, help="File name, path suffix, or subdirectory")
    p_outline.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_outline.add_argument("--ext", default=None, help="Extension filter (e.g. .py,.kt)")
    p_outline.add_argument("--props", action="store_true", help="Include class/module properties and constants")

    p_get = subparsers.add_parser("get", help="Fetch exact symbol(s), line range, or word-match context from disk")
    p_get.add_argument("target", help="File name or path (supports shorthand File.py:start-end)")
    p_get.add_argument("--symbol", default=None, help="Function, class, section, or text fallback to fetch")
    p_get.add_argument("--symbols", default=None, help="Comma-separated symbol names to batch-fetch from target file")
    p_get.add_argument("--lines", default=None, help="Line range START-END or LINE (e.g. 120-165)")
    p_get.add_argument("--raw", action="store_true", help="Print verbatim code without line numbers")
    p_get.add_argument("--context", type=int, default=0, help="Extra context lines before and after")
    p_get.add_argument("--max-lines", type=int, default=250, help="Token guard line cap (0 = unlimited)")
    p_get.add_argument("--all", action="store_true", help="Print full block even when exceeding --max-lines")
    p_get.add_argument("--path", default=".", help="Project directory (default: current directory)")

    p_refs = subparsers.add_parser("refs", help="Find cross-file symbol references with enclosing owners")
    p_refs.add_argument("symbol", help="Symbol name to search")
    p_refs.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_refs.add_argument("--ext", default=None, help="Extension filter (e.g. .py,.ts)")
    p_refs.add_argument("--dir", default=None, help="Subdirectory filter")
    p_refs.add_argument("--context", type=int, default=0, help="Context lines around each match")
    p_refs.add_argument("--limit", type=int, default=30, help="Maximum matches to show (0 = all)")
    p_refs.add_argument("--substring", action="store_true", help="Match substrings instead of whole words")

    p_ask = subparsers.add_parser("ask", help="Answer a codebase question using local RAG + local LLM")
    p_ask.add_argument("question", help="Question to answer")
    p_ask.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_ask.add_argument("--model", default=None, help="Chat model name (auto-detected if omitted)")
    p_ask.add_argument("--top", type=int, default=4, help="Number of context chunks (default: 4)")

    p_status = subparsers.add_parser("status", help="Show provider status, index stats, and stale-file state")
    p_status.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_status.add_argument("--wake", action="store_true", help="Wake Windows WSL Ollama if asleep")

    p_setup = subparsers.add_parser("setup", help="Configure local embedding provider (Ollama, WSL, OpenAI-compat, or none)")
    p_setup.add_argument("--provider", choices=VALID_PROVIDERS, default=None, help="Configure provider non-interactively")
    p_setup.add_argument("--ollama-url", default=None, help="Ollama base URL")
    p_setup.add_argument("--wsl-distro", default=None, help="Windows WSL distro name")
    p_setup.add_argument("--embed-model", default=None, help="Ollama embedding model")
    p_setup.add_argument("--openai-base-url", default=None, help="OpenAI-compatible /v1 base URL")
    p_setup.add_argument("--openai-api-key-env", default=None, help="Environment variable holding optional API key")
    p_setup.add_argument("--openai-embed-model", default=None, help="OpenAI-compatible embedding model")
    p_setup.add_argument("--llm-model", default=None, help="Default local chat model for `locrag ask`")
    p_setup.add_argument("--non-interactive", action="store_true", help="Save without interactive prompts")

    subparsers.add_parser("mcp", help="Run stdio JSON-RPC 2.0 MCP server")

    p_stats = subparsers.add_parser("stats", help="Show local cumulative token-savings summary")
    p_stats.add_argument("--reset", action="store_true", help="Clear locally stored token-savings history")
    p_stats.add_argument("--json", action="store_true", help="Print stats as JSON")

    p_bench = subparsers.add_parser("bench", help="Measure raw file reads vs locrag token footprint in a repository")
    p_bench.add_argument("--path", default=".", help="Project directory to benchmark (default: current directory)")

    p_context = subparsers.add_parser("context", help="1-shot context pack: semantic hits, file outlines, and callers")
    p_context.add_argument("task", help="Natural-language bug report, feature goal, or investigation query")
    p_context.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_context.add_argument("--top", type=int, default=5, help="Maximum search hits (default: 5)")
    p_context.add_argument("--mode", choices=["hybrid", "vector", "keyword"], default="hybrid", help="Retrieval mode")
    p_context.add_argument("--ext", default=None, help="Comma-separated extension filter")
    p_context.add_argument("--dir", default=None, help="Subdirectory prefix filter")
    p_context.add_argument("--max-refs", type=int, default=8, help="Maximum cross-file caller lines (default: 8)")

    p_dupes = subparsers.add_parser("dupes", help="Find near-duplicate code blocks via stored chunk vectors (0 extra Ollama calls)")
    p_dupes.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_dupes.add_argument("--threshold", type=float, default=0.85, help="Minimum cosine similarity (default: 0.85)")
    p_dupes.add_argument("--top", type=int, default=15, help="Maximum duplicate pairs to print (default: 15)")
    p_dupes.add_argument("--ext", default=None, help="Comma-separated extension filter")
    p_dupes.add_argument("--dir", default=None, help="Subdirectory prefix filter")
    p_dupes.add_argument("--same-file", action="store_true", help="Include non-overlapping pairs inside the same file")

    p_similar = subparsers.add_parser("similar", help="Find code blocks semantically similar to a target symbol or slice")
    p_similar.add_argument("target", help="Target symbol or slice (file.py:symbol, file.py:start-end, or symbol)")
    p_similar.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_similar.add_argument("--top", type=int, default=5, help="Maximum similar blocks to print (default: 5)")
    p_similar.add_argument("--ext", default=None, help="Comma-separated extension filter")
    p_similar.add_argument("--dir", default=None, help="Subdirectory prefix filter")

    p_map = subparsers.add_parser("map", help="Render a compact 1-screen repository symbol map (0-Ollama)")
    p_map.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_map.add_argument("--dir", default=None, help="Subdirectory prefix filter")
    p_map.add_argument("--ext", default=None, help="Comma-separated extension filter")
    p_map.add_argument("--max-files", type=int, default=40, help="Maximum files to show (default: 40)")

    p_find = subparsers.add_parser("find", help="Locate global symbol definitions from SQLite or disk (0-Ollama)")
    p_find.add_argument("symbol", help="Symbol name or substring")
    p_find.add_argument("--path", default=".", help="Project directory (default: current directory)")
    p_find.add_argument("--kind", default=None, help="Optional symbol kind filter (e.g. class, fun, method)")
    p_find.add_argument("--dir", default=None, help="Subdirectory prefix filter")
    p_find.add_argument("--ext", default=None, help="Comma-separated extension filter")
    p_find.add_argument("--limit", type=int, default=30, help="Maximum matches to return (default: 30)")

    p_hook = subparsers.add_parser("hook", help="Run lifecycle hook handler (pre-read, post-write, sync-worker)")
    p_hook.add_argument("mode", choices=["pre-read", "post-write", "sync-worker"])
    p_hook.add_argument("extra", nargs="*", help=argparse.SUPPRESS)

    subparsers.add_parser("version", help="Print installed locrag version")

    return parser


def main(argv: list[str] | None = None):
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.subcommand == "version":
            print(f"locrag {__version__}")
        elif args.subcommand == "scan":
            print(run_scan(args.path, write_config=args.write_config)["text"])
        elif args.subcommand == "index":
            run_index(
                args.path,
                reindex=args.reindex,
                if_online=args.if_online,
                keyword_only=args.keyword_only,
                embed=args.embed,
                stream=sys.stdout,
            )
        elif args.subcommand == "search":
            res = run_search(
                args.path,
                args.query,
                top_k=args.top,
                mode=args.mode,
                ext_arg=args.ext,
                sub_dir=args.dir,
                compact=args.compact,
                full=args.full,
                raw=args.raw,
                max_lines=args.max_lines,
                no_sync=args.no_sync,
            )
            print(res["text"])
        elif args.subcommand == "outline":
            print(run_outline(args.path, target=args.target, ext_arg=args.ext, include_props=args.props)["text"])
        elif args.subcommand == "get":
            batch_syms = [s.strip() for s in args.symbols.split(",")] if args.symbols else None
            res = run_get(
                args.path,
                args.target,
                symbol=args.symbol,
                symbols=batch_syms,
                lines_arg=args.lines,
                raw=args.raw,
                context=args.context,
                max_lines=args.max_lines,
                show_all=args.all,
            )
            print(res["text"])
        elif args.subcommand == "refs":
            res = run_refs(
                args.path,
                args.symbol,
                ext_arg=args.ext,
                sub_dir=args.dir,
                context=args.context,
                limit=args.limit,
                substring=args.substring,
            )
            print(res["text"])
        elif args.subcommand == "ask":
            print(run_ask(args.path, args.question, model=args.model, top_k=args.top)["text"])
        elif args.subcommand == "status":
            print(run_status(args.path, wake=args.wake)["text"])
        elif args.subcommand == "setup":
            run_setup(
                interactive=(not args.non_interactive and args.provider is None),
                provider=args.provider,
                ollama_url=args.ollama_url,
                wsl_distro=args.wsl_distro,
                embed_model=args.embed_model,
                openai_base_url=args.openai_base_url,
                openai_api_key_env=args.openai_api_key_env,
                openai_embed_model=args.openai_embed_model,
                llm_model=args.llm_model,
            )
        elif args.subcommand == "mcp":
            mcp_main()
        elif args.subcommand == "stats":
            if args.reset:
                cleared = reset_stats()
                print(f"[OK] Reset local stats at {cleared}")
            else:
                data = load_stats()
                if args.json:
                    import json

                    print(json.dumps(data, indent=2))
                else:
                    print(format_stats_card(data))
        elif args.subcommand == "bench":
            report = run_benchmark(Path(args.path))
            print(format_bench_markdown(report))
        elif args.subcommand == "context":
            print(
                run_context(
                    args.path,
                    args.task,
                    top_k=args.top,
                    ext_arg=args.ext,
                    sub_dir=args.dir,
                    mode=args.mode,
                    max_refs=args.max_refs,
                )["text"]
            )
        elif args.subcommand == "dupes":
            print(
                run_dupes(
                    args.path,
                    threshold=args.threshold,
                    top_k=args.top,
                    ext_arg=args.ext,
                    sub_dir=args.dir,
                    include_same_file=args.same_file,
                )["text"]
            )
        elif args.subcommand == "similar":
            print(
                run_similar(
                    args.path,
                    args.target,
                    top_k=args.top,
                    ext_arg=args.ext,
                    sub_dir=args.dir,
                )["text"]
            )
        elif args.subcommand == "map":
            print(
                run_map(
                    args.path,
                    sub_dir=args.dir,
                    ext_arg=args.ext,
                    max_files=args.max_files,
                )["text"]
            )
        elif args.subcommand == "find":
            print(
                run_find(
                    args.path,
                    args.symbol,
                    kind=args.kind,
                    sub_dir=args.dir,
                    ext_arg=args.ext,
                    limit=args.limit,
                )["text"]
            )
        elif args.subcommand == "hook":
            hooks_main([args.mode, *args.extra])
    except (LocRagError, RuntimeError) as exc:
        print(f"[!] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
