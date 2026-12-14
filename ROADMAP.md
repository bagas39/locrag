# locrag Roadmap

## v1.0.0 (Current)

- Modular Python 3.10+ package (`src/locrag/`) with zero required third-party dependencies and automatic pure-Python vector fallback when `numpy` is absent.
- Cross-platform provider support: Native Ollama (macOS/Linux/Windows), Windows WSL Ollama (configurable distro), OpenAI-compatible `/v1/embeddings` endpoints (LM Studio, llama.cpp, vLLM), and Zero-Ollama low-RAM mode.
- Config-driven 3-engine symbol extractor (`brace`, `indent`, `line`) supporting 18+ built-in extensions (including Swift and Ruby) plus `.ipynb` notebooks.
- SQLite Schema v3 + FTS5 BM25 + RRF hybrid search stored locally in `.locrag/` with 2-layer sync (instant Layer 1 `symbols` + `FTS5`, lazy Layer 2 vector backfill via `--embed`).
- Model-agnostic local embeddings (`qwen3-embedding:0.6b` default, smart auto-detect for `embeddinggemma-2`, `bge-m3`, `nomic-embed-text`) with automatic model-family task prefixes and `keep_alive`.
- Vector-powered refactoring & triage insights (`locrag dupes`, `locrag similar`, `locrag context`) plus 0-Ollama `map`, `find`, and batch `get --symbols`.
- Local-only cumulative token-savings tracker (`locrag stats` and MCP `locrag_stats`).
- Optional zero-dependency stdio JSON-RPC 2.0 MCP server (`locrag mcp`, 12 tools).
- Cross-platform fail-open lifecycle hooks (`pre-read`, `post-write`) for Claude Code and Antigravity.
- Multi-door distribution: `npx locrag`, `skills.sh`, `pyproject.toml` (`uvx`/`pipx`), and native plugin manifests for Claude Code, Antigravity, Cursor, and Codex.
- Reproducible token-saving benchmark (`bench/benchmark.py`) and cross-OS GitHub Actions CI + tag release workflows.

## Planned

- **v1.1.0**: Built-in benchmark dataset across multiple open-source repositories (TypeScript, Go, Rust, Python, Kotlin) plus additional built-in language rules (`.ex`, `.lua`, `.zig`).
- **v1.2.0**: Optional `tree-sitter` parser plugin (`locrag[treesitter]`) for projects that want AST-exact symbol boundaries alongside the zero-dependency regex engines.
- **v1.3.0**: Additional verified agent plugin doors as more editors standardize skill and plugin manifests.
