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

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "locrag_scan",
        "description": "Profile a repository's folders, file counts, and symbol-rule coverage in ~15 lines with zero LLM calls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "write_config": {"type": "boolean", "description": "Create starter .locrag/config.json if missing."},
            },
        },
    },
    {
        "name": "locrag_outline",
        "description": "List classes, functions, sections, and line ranges directly from disk.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "File name, relative path, or subdirectory (optional)."},
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "ext": {"type": "string", "description": "Comma-separated extensions (e.g. '.py,.ts')."},
                "props": {"type": "boolean", "description": "Include top-level and class properties/constants."},
            },
        },
    },
    {
        "name": "locrag_get",
        "description": "Fetch an exact function, symbol, or line range from disk instead of reading an entire file.",
        "inputSchema": {
            "type": "object",
            "required": ["target"],
            "properties": {
                "target": {"type": "string", "description": "File path or shorthand File.py:start-end."},
                "symbol": {"type": "string", "description": "Symbol name or text fallback to retrieve."},
                "symbols": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Batch list of symbol names to retrieve from target file.",
                },
                "lines": {"type": "string", "description": "Line range START-END or single line."},
                "raw": {"type": "boolean", "description": "Return verbatim text without line numbers."},
                "context": {"type": "integer", "description": "Extra context lines before and after."},
                "max_lines": {"type": "integer", "description": "Line guard limit (default 250; 0 = unlimited)."},
                "all": {"type": "boolean", "description": "Return full block even if exceeding max_lines."},
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
            },
        },
    },
    {
        "name": "locrag_refs",
        "description": "Find cross-file references to a symbol with enclosing owner symbols.",
        "inputSchema": {
            "type": "object",
            "required": ["symbol"],
            "properties": {
                "symbol": {"type": "string", "description": "Identifier or symbol name to search."},
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "ext": {"type": "string", "description": "Comma-separated extensions."},
                "dir": {"type": "string", "description": "Subdirectory filter."},
                "context": {"type": "integer", "description": "Surrounding context lines per match."},
                "limit": {"type": "integer", "description": "Maximum matches to return (default 30; 0 = all)."},
                "substring": {"type": "boolean", "description": "Match substrings instead of whole words."},
            },
        },
    },
    {
        "name": "locrag_search",
        "description": "Search codebase using hybrid RRF (local embeddings + FTS5 BM25) or zero-Ollama keyword mode.",
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string", "description": "Natural-language or symbol query."},
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "top": {"type": "integer", "description": "Number of results (default 5)."},
                "mode": {"type": "string", "enum": ["hybrid", "vector", "keyword"], "description": "Search mode."},
                "ext": {"type": "string", "description": "Comma-separated extensions."},
                "dir": {"type": "string", "description": "Subdirectory filter."},
                "compact": {"type": "boolean", "description": "Return compact location and 3-line preview."},
                "full": {"type": "boolean", "description": "Return full chunk contents."},
                "raw": {"type": "boolean", "description": "Return raw chunk text."},
                "no_sync": {"type": "boolean", "description": "Skip stale-file check before querying."},
            },
        },
    },
    {
        "name": "locrag_index",
        "description": "Build or incrementally update the local SQLite index.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "reindex": {"type": "boolean", "description": "Force full re-index."},
                "if_online": {"type": "boolean", "description": "Skip silently if embedding provider is offline."},
                "keyword_only": {"type": "boolean", "description": "Index symbols and FTS5 tokens without embeddings."},
                "embed": {"type": "boolean", "description": "Require provider and backfill missing Layer 2 embeddings."},
            },
        },
    },
    {
        "name": "locrag_context",
        "description": "Build a 1-shot context pack (top semantic matches, file outlines, and callers) for a task or bug.",
        "inputSchema": {
            "type": "object",
            "required": ["task"],
            "properties": {
                "task": {"type": "string", "description": "Bug description, feature goal, or question."},
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "top": {"type": "integer", "description": "Maximum matches (default 5)."},
                "mode": {"type": "string", "enum": ["hybrid", "vector", "keyword"], "description": "Search mode."},
                "ext": {"type": "string", "description": "Comma-separated extensions."},
                "dir": {"type": "string", "description": "Subdirectory filter."},
                "max_refs": {"type": "integer", "description": "Maximum caller lines (default 8)."},
            },
        },
    },
    {
        "name": "locrag_dupes",
        "description": "Detect near-duplicate code blocks across stored vectors (or pass target for similar blocks) with 0 extra Ollama calls.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "target": {"type": "string", "description": "Optional file.py:symbol or symbol to find similar blocks instead of all pairs."},
                "threshold": {"type": "number", "description": "Minimum cosine similarity for pair mode (default 0.85)."},
                "top": {"type": "integer", "description": "Maximum results (default 15 for dupes, 5 for similar)."},
                "ext": {"type": "string", "description": "Comma-separated extensions."},
                "dir": {"type": "string", "description": "Subdirectory filter."},
                "same_file": {"type": "boolean", "description": "Include non-overlapping pairs in the same file."},
            },
        },
    },
    {
        "name": "locrag_map",
        "description": "Return a 1-screen repository symbol map from SQLite or disk (0-Ollama).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "dir": {"type": "string", "description": "Subdirectory filter."},
                "ext": {"type": "string", "description": "Comma-separated extensions."},
                "max_files": {"type": "integer", "description": "Maximum files to include (default 40)."},
            },
        },
    },
    {
        "name": "locrag_find",
        "description": "Locate global symbol definitions across the codebase from SQLite or disk (0-Ollama).",
        "inputSchema": {
            "type": "object",
            "required": ["symbol"],
            "properties": {
                "symbol": {"type": "string", "description": "Symbol name or substring."},
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "kind": {"type": "string", "description": "Optional symbol kind filter."},
                "dir": {"type": "string", "description": "Subdirectory filter."},
                "ext": {"type": "string", "description": "Comma-separated extensions."},
                "limit": {"type": "integer", "description": "Maximum results (default 30)."},
            },
        },
    },
    {
        "name": "locrag_status",
        "description": "Check index health, stale files, active provider, and hardware acceleration status.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Project directory (default: current directory)."},
                "wake": {"type": "boolean", "description": "Attempt to wake WSL/Ollama if asleep."},
            },
        },
    },
    {
        "name": "locrag_stats",
        "description": "Show local cumulative token-savings summary (or reset stats).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "reset": {"type": "boolean", "description": "Clear locally stored savings history."},
                "as_json": {"type": "boolean", "description": "Return raw JSON stats instead of formatted card."},
            },
        },
    },
]


def _call_tool(name: str, args: dict) -> str:
    project_dir = str(args.get("path") or ".")
    if name == "locrag_scan":
        return run_scan(project_dir, write_config=bool(args.get("write_config", False)))["text"]
    if name == "locrag_outline":
        return run_outline(
            project_dir,
            target=args.get("target"),
            ext_arg=args.get("ext"),
            include_props=bool(args.get("props", False)),
        )["text"]
    if name == "locrag_get":
        target = args.get("target")
        if not target:
            raise LocRagError("Missing required parameter: target")
        raw_syms = args.get("symbols")
        batch_syms = [str(s) for s in raw_syms] if isinstance(raw_syms, list) else None
        return run_get(
            project_dir,
            str(target),
            symbol=args.get("symbol"),
            symbols=batch_syms,
            lines_arg=args.get("lines"),
            raw=bool(args.get("raw", False)),
            context=int(args.get("context", 0) or 0),
            max_lines=int(args["max_lines"]) if "max_lines" in args and args["max_lines"] is not None else 250,
            show_all=bool(args.get("all", False)),
        )["text"]
    if name == "locrag_refs":
        symbol = args.get("symbol")
        if not symbol:
            raise LocRagError("Missing required parameter: symbol")
        return run_refs(
            project_dir,
            str(symbol),
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            context=int(args.get("context", 0) or 0),
            limit=int(args["limit"]) if "limit" in args and args["limit"] is not None else 30,
            substring=bool(args.get("substring", False)),
        )["text"]
    if name == "locrag_search":
        query = args.get("query")
        if not query:
            raise LocRagError("Missing required parameter: query")
        return run_search(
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
        )["text"]
    if name == "locrag_index":
        return run_index(
            project_dir,
            reindex=bool(args.get("reindex", False)),
            if_online=bool(args.get("if_online", False)),
            keyword_only=bool(args.get("keyword_only", False)),
            embed=bool(args.get("embed", False)),
            stream=None,
        )["text"]
    if name == "locrag_context":
        task = args.get("task")
        if not task:
            raise LocRagError("Missing required parameter: task")
        return run_context(
            project_dir,
            str(task),
            top_k=int(args["top"]) if "top" in args and args["top"] is not None else 5,
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            mode=str(args.get("mode") or "hybrid"),
            max_refs=int(args["max_refs"]) if "max_refs" in args and args["max_refs"] is not None else 8,
        )["text"]
    if name == "locrag_dupes":
        target = args.get("target")
        if target:
            return run_similar(
                project_dir,
                str(target),
                top_k=int(args["top"]) if "top" in args and args["top"] is not None else 5,
                ext_arg=args.get("ext"),
                sub_dir=args.get("dir"),
            )["text"]
        return run_dupes(
            project_dir,
            threshold=float(args["threshold"]) if "threshold" in args and args["threshold"] is not None else 0.85,
            top_k=int(args["top"]) if "top" in args and args["top"] is not None else 15,
            ext_arg=args.get("ext"),
            sub_dir=args.get("dir"),
            include_same_file=bool(args.get("same_file", False)),
        )["text"]
    if name == "locrag_map":
        return run_map(
            project_dir,
            sub_dir=args.get("dir"),
            ext_arg=args.get("ext"),
            max_files=int(args["max_files"]) if "max_files" in args and args["max_files"] is not None else 40,
        )["text"]
    if name == "locrag_find":
        symbol = args.get("symbol")
        if not symbol:
            raise LocRagError("Missing required parameter: symbol")
        return run_find(
            project_dir,
            str(symbol),
            kind=args.get("kind"),
            sub_dir=args.get("dir"),
            ext_arg=args.get("ext"),
            limit=int(args["limit"]) if "limit" in args and args["limit"] is not None else 30,
        )["text"]
    if name == "locrag_status":
        return run_status(project_dir, wake=bool(args.get("wake", False)))["text"]
    if name == "locrag_stats":
        if bool(args.get("reset", False)):
            cleared = reset_stats()
            return f"[OK] Reset local stats at {cleared}"
        data = load_stats()
        if bool(args.get("as_json", False)):
            return json.dumps(data, indent=2)
        return format_stats_card(data)
    raise LocRagError(f"Unknown tool: {name}")


def _handle_request(msg: dict) -> dict | None:
    req_id = msg.get("id")
    method = msg.get("method", "")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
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
            text = _call_tool(tool_name, tool_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": text}], "isError": False},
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
