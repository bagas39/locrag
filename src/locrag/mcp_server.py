# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Zero-dependency JSON-RPC 2.0 stdio MCP server exposing locrag tools."""

import json
import sys

from . import __version__
from .insights import run_context, run_dupes, run_find, run_map, run_similar
from .search import (
    LocRagError,
    run_get,
    run_index,
    run_outline,
    run_refs,
    run_scan,
    run_search,
    run_status,
)
from .stats import format_stats_card, load_stats, reset_stats

SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
PROTOCOL_VERSION = "2025-06-18"


def _annotations(
    title: str,
    *,
    read_only: bool = True,
    destructive: bool = False,
    idempotent: bool = True,
    open_world: bool = False,
) -> dict:
    return {
        "title": title,
        "readOnlyHint": read_only,
        "destructiveHint": destructive,
        "idempotentHint": idempotent,
        "openWorldHint": open_world,
    }


def _output_schema(properties: dict, required: list[str]) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


TOOLS = [
    {
        "name": "locrag_scan",
        "title": "Scan Repository Profile",
        "description": (
            "Profile a repository's folders, file counts, ignored paths, and symbol-rule coverage "
            "in ~15 lines with zero LLM calls and no embedding requirements. "
            "Use this first when entering an unfamiliar project; for a symbol list across modules use locrag_map instead. "
            "Read-only by default; setting write_config=true creates a starter .locrag/config.json if missing without modifying source files."
        ),
        "annotations": _annotations("Scan Repository Profile", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "write_config": {
                    "type": "boolean",
                    "description": "Write a starter .locrag/config.json template if missing (default: false; side effect on disk).",
                },
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Formatted ~15-line repository profile summary."},
                "project_dir": {"type": "string", "description": "Resolved absolute path of the scanned project."},
                "total_files": {"type": "integer", "description": "Count of active text files discovered."},
                "config_written": {"type": "boolean", "description": "True if a new starter config file was created."},
            },
            ["text", "project_dir", "total_files", "config_written"],
        ),
    },
    {
        "name": "locrag_outline",
        "title": "List File Symbols & Line Ranges",
        "description": (
            "List classes, functions, methods, sections, and exact start-end line ranges directly from disk with zero LLM calls. "
            "Use this before editing or calling locrag_get on a known file or directory; for searching a symbol name globally use locrag_find, "
            "and for a 1-screen repo summary use locrag_map. "
            "Purely read-only; returns sorted file outlines with line spans or a concise message if no files match."
        ),
        "annotations": _annotations("List File Symbols & Line Ranges", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "target": {"type": "string", "description": "Relative file path, filename, or subdirectory to inspect (optional; defaults to whole project)."},
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter (for example '.py,.ts')."},
                "props": {"type": "boolean", "description": "Include top-level constants and class properties in addition to functions/classes (default: false)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Formatted symbol outlines with line ranges per file."},
                "file_count": {"type": "integer", "description": "Number of files included in the outline."},
            },
            ["text", "file_count"],
        ),
    },
    {
        "name": "locrag_get",
        "title": "Fetch Exact Symbol or Line Slice",
        "description": (
            "Read exact functions, classes, methods, or line ranges from disk instead of loading an entire source file. "
            "Prefer symbol or batch symbols lookup after locrag_outline, locrag_find, or locrag_search; use raw=true to get verbatim text for exact edits. "
            "Purely read-only; enforces max_lines (default 250; set all=true or max_lines=0 to disable truncation) and raises an explicit error if the target file or symbol is not found."
        ),
        "annotations": _annotations("Fetch Exact Symbol or Line Slice", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "additionalProperties": False,
            "properties": {
                "target": {"type": "string", "description": "Relative file path or shorthand File.py:start-end."},
                "symbol": {"type": "string", "description": "Single symbol name (or text fallback) to extract from target file."},
                "symbols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Batch list of symbol names to extract from the same target file in one call.",
                },
                "lines": {"type": "string", "description": "Explicit line range START-END or single line number."},
                "raw": {"type": "boolean", "description": "Return verbatim source lines without line-number prefixes (default: false)."},
                "context": {"type": "integer", "minimum": 0, "description": "Extra surrounding lines to include before and after each slice (default: 0)."},
                "max_lines": {"type": "integer", "minimum": 0, "description": "Line truncation guard limit (default: 250; 0 disables limit)."},
                "all": {"type": "boolean", "description": "Return full block even when exceeding max_lines (default: false)."},
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Formatted or verbatim code slices, possibly truncated by max_lines."},
                "file_path": {"type": "string", "description": "Resolved project-relative file path."},
                "range_count": {"type": "integer", "description": "Number of line ranges returned."},
            },
            ["text", "file_path", "range_count"],
        ),
    },
    {
        "name": "locrag_refs",
        "title": "Trace Cross-File Symbol Callers",
        "description": (
            "Search all occurrences of a symbol across the repository annotated with each match's enclosing owner function or class. "
            "Use this to audit callers before refactoring; to find where a symbol is defined use locrag_find instead, and for conceptual queries use locrag_search. "
            "Purely read-only disk scan with zero LLM calls; caps results at limit (default 30; 0 = all) ordered by file path and returns a clear zero-match summary if absent."
        ),
        "annotations": _annotations("Trace Cross-File Symbol Callers", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "required": ["symbol"],
            "additionalProperties": False,
            "properties": {
                "symbol": {"type": "string", "description": "Identifier or symbol name to search across files."},
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter."},
                "dir": {"type": "string", "description": "Restrict scan to a project-relative subdirectory."},
                "context": {"type": "integer", "minimum": 0, "description": "Surrounding context lines per match (default: 0)."},
                "limit": {"type": "integer", "minimum": 0, "description": "Maximum matches to return (default: 30; 0 = unlimited)."},
                "substring": {"type": "boolean", "description": "Match substrings instead of whole-word boundaries (default: false)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Cross-file references grouped with enclosing owner symbols and totals."},
                "total": {"type": "integer", "description": "Total matching lines found across scanned files."},
                "file_count": {"type": "integer", "description": "Number of distinct files containing matches."},
                "returned": {"type": "integer", "description": "Number of matches included after applying limit."},
            },
            ["text", "total", "file_count", "returned"],
        ),
    },
    {
        "name": "locrag_search",
        "title": "Hybrid Semantic & Keyword Search",
        "description": (
            "Search the indexed codebase by natural-language intent or exact symbols using hybrid RRF (local embeddings + SQLite FTS5 BM25) or zero-Ollama keyword mode. "
            "Use this when you do not know exact file or symbol names; prefer locrag_context for a full 1-shot investigation pack, locrag_find for known definitions, and locrag_refs for callers. "
            "Auto-syncs modified files into local .locrag/codebase.db before querying unless no_sync=true, and falls back gracefully to keyword mode when no local embedding server is reachable."
        ),
        "annotations": _annotations("Hybrid Semantic & Keyword Search", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "additionalProperties": False,
            "properties": {
                "query": {"type": "string", "description": "Natural-language question or symbol/keyword query."},
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "top": {"type": "integer", "minimum": 1, "description": "Maximum number of ranked chunks to return (default: 5)."},
                "mode": {"type": "string", "enum": ["hybrid", "vector", "keyword"], "description": "Retrieval mode (default: 'hybrid', auto-falls back to 'keyword' if embeddings unavailable)."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter."},
                "dir": {"type": "string", "description": "Restrict results to a project-relative subdirectory."},
                "compact": {"type": "boolean", "description": "Return file locations, line ranges, scores, and 3-line previews to save tokens (default: false)."},
                "full": {"type": "boolean", "description": "Include full chunk contents instead of truncated snippets (default: false)."},
                "raw": {"type": "boolean", "description": "Return raw chunk text without decorative headers (default: false)."},
                "no_sync": {"type": "boolean", "description": "Skip incremental stale-file sync before querying (default: false)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Ranked search hits with file locations, symbol names, scores, and code snippets."},
                "mode": {"type": "string", "description": "Effective retrieval mode used ('hybrid', 'vector', or 'keyword')."},
                "result_count": {"type": "integer", "description": "Number of ranked results returned."},
            },
            ["text", "mode", "result_count"],
        ),
    },
    {
        "name": "locrag_index",
        "title": "Build or Update Local Code Index",
        "description": (
            "Build or incrementally synchronize the local .locrag/codebase.db SQLite index for a repository. "
            "Run this explicitly before locrag_dupes or when switching embedding models; locrag_search and locrag_context auto-sync incrementally unless no_sync=true. "
            "Layer 1 (files, symbols, SQLite FTS5) always runs on CPU; Layer 2 local embeddings backfill when Ollama/LM Studio is active, skip gracefully on keyword_only=true or if_online=true, or error if embed=true while offline."
        ),
        "annotations": _annotations("Build or Update Local Code Index", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "reindex": {"type": "boolean", "description": "Rebuild the index from scratch instead of updating only changed files (default: false)."},
                "if_online": {"type": "boolean", "description": "Update Layer 1 immediately and skip Layer 2 embeddings silently if provider is offline (default: false)."},
                "keyword_only": {"type": "boolean", "description": "Index symbols and FTS5 tokens with zero embedding calls (default: false)."},
                "embed": {"type": "boolean", "description": "Require an online local embedding provider and backfill all missing chunk vectors (default: false)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Indexing log and summary statistics."},
                "changed": {"type": "integer", "description": "Count of new or modified files processed."},
                "files": {"type": "integer", "description": "Total indexed files in codebase.db."},
                "chunks": {"type": "integer", "description": "Total indexed chunks in codebase.db."},
                "symbols": {"type": "integer", "description": "Total indexed symbols in codebase.db."},
            },
            ["text", "changed", "files", "chunks", "symbols"],
        ),
    },
    {
        "name": "locrag_context",
        "title": "Build 1-Shot Investigation Pack",
        "description": (
            "Assemble a 1-shot investigation pack containing top matching code chunks, matched files' symbol outlines, and cross-file callers for a bug report or feature task. "
            "Prefer this over separate locrag_search + locrag_outline + locrag_refs calls when starting work on an unfamiliar issue; use locrag_get afterward to inspect exact slices. "
            "Incrementally syncs local .locrag/codebase.db on query and automatically falls back to SQLite FTS5 keyword retrieval if embeddings are offline."
        ),
        "annotations": _annotations("Build 1-Shot Investigation Pack", read_only=False, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "required": ["task"],
            "additionalProperties": False,
            "properties": {
                "task": {"type": "string", "description": "Natural-language bug report, feature description, or architectural question."},
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "top": {"type": "integer", "minimum": 1, "description": "Maximum semantic matches to include (default: 5)."},
                "mode": {"type": "string", "enum": ["hybrid", "vector", "keyword"], "description": "Retrieval mode (default: 'hybrid')."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter."},
                "dir": {"type": "string", "description": "Restrict pack to a project-relative subdirectory."},
                "max_refs": {"type": "integer", "minimum": 0, "description": "Maximum cross-file caller lines to include (default: 8)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Combined markdown/text pack with matches, file outlines, and callers."},
                "result_count": {"type": "integer", "description": "Number of top matching code blocks included."},
            },
            ["text", "result_count"],
        ),
    },
    {
        "name": "locrag_dupes",
        "title": "Detect Semantic Duplicate or Similar Code",
        "description": (
            "Compute cosine similarity across already-stored chunk vectors in .locrag/codebase.db with zero extra Ollama calls. "
            "Requires existing local vectors (run locrag_index first). Omit target to find cross-file near-duplicate function pairs above threshold; "
            "pass target ('file.py:symbol' or symbol name) to find code blocks most similar to that specific implementation. Purely read-only."
        ),
        "annotations": _annotations("Detect Semantic Duplicate or Similar Code", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "target": {"type": "string", "description": "Optional target ('file.py:symbol' or symbol name) to run similarity mode instead of global duplicate pairs."},
                "threshold": {"type": "number", "minimum": 0.0, "maximum": 1.0, "description": "Minimum cosine similarity for duplicate pair mode (default: 0.85)."},
                "top": {"type": "integer", "minimum": 1, "description": "Maximum pairs or matches to return (default: 15 for dupes, 5 for similar)."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter."},
                "dir": {"type": "string", "description": "Restrict scan to a project-relative subdirectory."},
                "same_file": {"type": "boolean", "description": "Include non-overlapping pairs within the same file (default: false)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Ranked duplicate pairs or similar blocks with cosine similarity scores."},
                "mode": {"type": "string", "enum": ["dupes", "similar"], "description": "Analysis mode executed."},
                "result_count": {"type": "integer", "description": "Number of pairs or similar blocks returned."},
            },
            ["text", "mode", "result_count"],
        ),
    },
    {
        "name": "locrag_map",
        "title": "Generate Repository Symbol Map",
        "description": (
            "Return a compact 1-screen architecture map listing files, classes, and key function signatures from SQLite or disk with zero Ollama calls. "
            "Prefer this over locrag_outline when orienting across an entire repository or subdirectory, and use locrag_find when looking up one specific symbol name. "
            "Purely read-only; ordered deterministically by relative path and capped at max_files (default 40)."
        ),
        "annotations": _annotations("Generate Repository Symbol Map", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "dir": {"type": "string", "description": "Restrict map to a project-relative subdirectory."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter."},
                "max_files": {"type": "integer", "minimum": 1, "description": "Maximum files to include before truncating (default: 40)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "1-screen symbol map grouped by relative file path."},
                "file_count": {"type": "integer", "description": "Number of files rendered in the map."},
            },
            ["text", "file_count"],
        ),
    },
    {
        "name": "locrag_find",
        "title": "Find Global Symbol Definitions",
        "description": (
            "Locate symbol definitions (classes, functions, methods, interfaces) across the repository from local SQLite or disk with zero Ollama calls. "
            "Prefer this over locrag_outline when you know the symbol name but not its file, over locrag_refs when you want definitions rather than call sites, and over locrag_search for exact identifier lookup. "
            "Purely read-only; returns matches ordered by exact then prefix then substring relevance with file paths and line ranges capped by limit (default 30), or a clear not-found message."
        ),
        "annotations": _annotations("Find Global Symbol Definitions", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "required": ["symbol"],
            "additionalProperties": False,
            "properties": {
                "symbol": {"type": "string", "description": "Symbol name, qualified name, or substring to find."},
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "kind": {"type": "string", "description": "Optional symbol kind filter (for example 'function', 'class', 'method')."},
                "dir": {"type": "string", "description": "Restrict lookup to a project-relative subdirectory."},
                "ext": {"type": "string", "description": "Comma-separated file extension filter."},
                "limit": {"type": "integer", "minimum": 1, "description": "Maximum matching definitions to return (default: 30)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Matching symbol definitions with kinds, files, and line ranges."},
                "match_count": {"type": "integer", "description": "Number of symbol definitions returned."},
            },
            ["text", "match_count"],
        ),
    },
    {
        "name": "locrag_status",
        "title": "Check Index & Provider Health",
        "description": (
            "Inspect local .locrag/codebase.db health, indexed file/chunk/symbol counts, pending Layer 2 embeddings, stale files, active embedding provider, and hardware status. "
            "Run this to diagnose why semantic/hybrid search fell back to keyword mode or before running locrag_dupes. "
            "Read-only check; setting wake=true attempts to wake a sleeping local WSL/Ollama instance."
        ),
        "annotations": _annotations("Check Index & Provider Health", read_only=True, destructive=False, idempotent=True),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "path": {"type": "string", "description": "Project root directory (default: current directory)."},
                "wake": {"type": "boolean", "description": "Attempt to start or wake sleeping local WSL/Ollama before probing (default: false)."},
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Detailed index and embedding provider diagnostic report."},
                "db_exists": {"type": "boolean", "description": "True if .locrag/codebase.db already exists on disk."},
            },
            ["text", "db_exists"],
        ),
    },
    {
        "name": "locrag_stats",
        "title": "Inspect or Reset Token-Savings Stats",
        "description": (
            "Read cumulative estimated token savings recorded locally in ~/.locrag/stats.json across locrag commands. "
            "Returns a formatted summary card by default or raw JSON when as_json=true. "
            "WARNING: setting reset=true irreversibly deletes ~/.locrag/stats.json and clears all recorded savings history."
        ),
        "annotations": _annotations("Inspect or Reset Token-Savings Stats", read_only=False, destructive=True, idempotent=False),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "reset": {
                    "type": "boolean",
                    "description": "DESTRUCTIVE: permanently delete ~/.locrag/stats.json and clear all recorded history (default: false).",
                },
                "as_json": {
                    "type": "boolean",
                    "description": "Return raw JSON string instead of the formatted ASCII summary card (default: false).",
                },
            },
        },
        "outputSchema": _output_schema(
            {
                "text": {"type": "string", "description": "Formatted stats card, raw JSON string, or reset confirmation."},
                "reset": {"type": "boolean", "description": "True if local stats history was cleared."},
                "events": {"type": "integer", "description": "Total recorded query events after this call."},
            },
            ["text", "reset", "events"],
        ),
    },
]


def _call_tool(name: str, args: dict) -> tuple[str, dict]:
    project_dir = str(args.get("path") or ".")
    if name == "locrag_scan":
        res = run_scan(project_dir, write_config=bool(args.get("write_config", False)))
        data = res.get("data") or {}
        text = res["text"]
        return text, {
            "text": text,
            "project_dir": str(data.get("project_dir", "")),
            "total_files": int(data.get("total_files", 0)),
            "config_written": bool(data.get("config_created", False)),
        }
    if name == "locrag_outline":
        res = run_outline(
            project_dir,
            target=args.get("target"),
            ext_arg=args.get("ext"),
            include_props=bool(args.get("props", False)),
        )
        text = res["text"]
        return text, {
            "text": text,
            "file_count": len(res.get("files", [])),
        }
    if name == "locrag_get":
        target = args.get("target")
        if not target:
            raise LocRagError("Missing required parameter: target")
        raw_syms = args.get("symbols")
        batch_syms = [str(s) for s in raw_syms] if isinstance(raw_syms, list) else None
        res = run_get(
            project_dir,
            str(target),
            symbol=args.get("symbol"),
            symbols=batch_syms,
            lines_arg=args.get("lines"),
            raw=bool(args.get("raw", False)),
            context=int(args.get("context", 0) or 0),
            max_lines=int(args["max_lines"]) if "max_lines" in args and args["max_lines"] is not None else 250,
            show_all=bool(args.get("all", False)),
        )
        text = res["text"]
        return text, {
            "text": text,
            "file_path": str(res.get("file_path", "")),
            "range_count": len(res.get("ranges", [])),
        }
    if name == "locrag_refs":
        symbol = args.get("symbol")
        if not symbol:
            raise LocRagError("Missing required parameter: symbol")
        res = run_refs(
            project_dir,
            str(symbol),
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            context=int(args.get("context", 0) or 0),
            limit=int(args["limit"]) if "limit" in args and args["limit"] is not None else 30,
            substring=bool(args.get("substring", False)),
        )
        text = res["text"]
        return text, {
            "text": text,
            "total": int(res.get("total", 0)),
            "file_count": int(res.get("files", 0)),
            "returned": len(res.get("matches", [])),
        }
    if name == "locrag_search":
        query = args.get("query")
        if not query:
            raise LocRagError("Missing required parameter: query")
        res = run_search(
            project_dir,
            str(query),
            top_k=int(args["top"]) if "top" in args and args["top"] is not None else 5,
            mode=str(args.get("mode") or "hybrid"),
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            compact=bool(args.get("compact", False)),
            full=bool(args.get("full", False)),
            raw=bool(args.get("raw", False)),
            no_sync=bool(args.get("no_sync", False)),
        )
        text = res["text"]
        return text, {
            "text": text,
            "mode": str(res.get("mode", "keyword")),
            "result_count": len(res.get("results", [])),
        }
    if name == "locrag_index":
        res = run_index(
            project_dir,
            reindex=bool(args.get("reindex", False)),
            if_online=bool(args.get("if_online", False)),
            keyword_only=bool(args.get("keyword_only", False)),
            embed=bool(args.get("embed", False)),
            stream=None,
        )
        text = res["text"]
        return text, {
            "text": text,
            "changed": int(res.get("changed", 0)),
            "files": int(res.get("files", 0)),
            "chunks": int(res.get("chunks", 0)),
            "symbols": int(res.get("symbols", 0)),
        }
    if name == "locrag_context":
        task = args.get("task")
        if not task:
            raise LocRagError("Missing required parameter: task")
        res = run_context(
            project_dir,
            str(task),
            top_k=int(args["top"]) if "top" in args and args["top"] is not None else 5,
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            mode=str(args.get("mode") or "hybrid"),
            max_refs=int(args["max_refs"]) if "max_refs" in args and args["max_refs"] is not None else 8,
        )
        text = res["text"]
        return text, {
            "text": text,
            "result_count": len(res.get("results", [])),
        }
    if name == "locrag_dupes":
        target = args.get("target")
        if target:
            res = run_similar(
                project_dir,
                str(target),
                top_k=int(args["top"]) if "top" in args and args["top"] is not None else 5,
                ext_arg=args.get("ext"),
                sub_dir=args.get("dir"),
            )
            text = res["text"]
            return text, {
                "text": text,
                "mode": "similar",
                "result_count": len(res.get("matches", [])),
            }
        res = run_dupes(
            project_dir,
            threshold=float(args["threshold"]) if "threshold" in args and args["threshold"] is not None else 0.85,
            top_k=int(args["top"]) if "top" in args and args["top"] is not None else 15,
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            include_same_file=bool(args.get("same_file", False)),
        )
        text = res["text"]
        return text, {
            "text": text,
            "mode": "dupes",
            "result_count": len(res.get("pairs", [])),
        }
    if name == "locrag_map":
        res = run_map(
            project_dir,
            sub_dir=args.get("dir"),
            ext_arg=args.get("ext"),
            max_files=int(args["max_files"]) if "max_files" in args and args["max_files"] is not None else 40,
        )
        text = res["text"]
        return text, {
            "text": text,
            "file_count": len(res.get("files", [])),
        }
    if name == "locrag_find":
        symbol = args.get("symbol")
        if not symbol:
            raise LocRagError("Missing required parameter: symbol")
        res = run_find(
            project_dir,
            str(symbol),
            kind=args.get("kind"),
            sub_dir=args.get("dir"),
            ext_arg=args.get("ext"),
            limit=int(args["limit"]) if "limit" in args and args["limit"] is not None else 30,
        )
        text = res["text"]
        return text, {
            "text": text,
            "match_count": len(res.get("matches", [])),
        }
    if name == "locrag_status":
        res = run_status(project_dir, wake=bool(args.get("wake", False)))
        text = res["text"]
        return text, {
            "text": text,
            "db_exists": bool(res.get("db_exists", False)),
        }
    if name == "locrag_stats":
        if bool(args.get("reset", False)):
            cleared = reset_stats()
            text = f"[OK] Reset local stats at {cleared}"
            return text, {"text": text, "reset": True, "events": 0}
        data = load_stats()
        text = json.dumps(data, indent=2) if bool(args.get("as_json", False)) else format_stats_card(data)
        return text, {
            "text": text,
            "reset": False,
            "events": int(data.get("total_queries", 0)),
        }
    raise LocRagError(f"Unknown tool: {name}")


def _handle_request(msg: dict) -> dict | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        negotiated = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": negotiated,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "locrag", "version": __version__},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        if not isinstance(tool_args, dict):
            tool_args = {}
        try:
            text, structured = _call_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": structured,
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def _write_response(payload: dict):
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def main():
    if hasattr(sys.stdin, "reconfigure"):
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_response({
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            })
            continue
        if not isinstance(msg, dict):
            continue
        resp = _handle_request(msg)
        if resp is not None:
            _write_response(resp)


if __name__ == "__main__":
    main()
