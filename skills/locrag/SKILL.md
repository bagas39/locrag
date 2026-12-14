---
name: locrag
description: >-
  MUST use before reading large source files (>150 lines), searching symbols or behavior,
  or tracing cross-file references. Provides zero-dependency symbol outlines, exact
  function/slice retrieval, cross-file callers, repo profiling, and hybrid local RAG
  (local embeddings + FTS5 BM25) with automatic zero-Ollama keyword fallback.
---

# locrag: Local Codebase RAG

`locrag` helps AI coding agents navigate repositories across any language (Python, JS/TS, Kotlin, Java, PHP/Blade, Go, Rust, C/C++, C#, Dart, GDScript, Vue/Svelte, SQL, Markdown, TOML, or custom rules) while avoiding full-file context bloat.

- **Local embeddings (0 cloud tokens):** Uses native Ollama (macOS, Linux, Windows), Windows WSL Ollama, or any OpenAI-compatible `/v1/embeddings` server (LM Studio, llama.cpp, vLLM).
- **Zero-Ollama / Low-RAM fallback:** `scan`, `outline`, `get`, `refs`, and `search --mode keyword` run locally from disk or SQLite FTS5 with zero GPU/Ollama requirements.

---

## Invocation

Prefer `locrag` if installed on `PATH`, `npx locrag <subcommand>`, or invoke the bundled launcher shipped alongside this `SKILL.md`:

- If `locrag` is on `PATH`: `locrag <subcommand> ...`
- Via Node wrapper: `npx locrag <subcommand> ...`
- Otherwise (cross-platform bundled script): `python3 "<skill-dir>/scripts/locrag_cli.py" <subcommand> ...` (use `python` on Windows)

---

## First-Run Onboarding (Any Repository)

When entering a repository for the first time (or when `.locrag/` does not exist yet):

1. **Profile the repository in ~15 lines (0 embeddings):**
   ```bash
   locrag scan
   ```
2. **Inspect `Markers`, `Folders`, `Ignored`, and `Text Exts`:**
   - Even without a config file, `locrag` respects `.gitignore`, skips `node_modules`/`vendor`/`build`/`dist`/lockfiles/minified/`>256KB`/binaries, and maps 16+ built-in extensions.
   - To add ignore rules or custom language `symbol_rules`, run `locrag scan --write-config` and edit `.locrag/config.json`.
3. **Build or update the local index:**
   ```bash
   locrag index
   ```
   On low-RAM machines or without a local embedding server, run:
   ```bash
   locrag index --keyword-only
   ```

---

## Daily Token-Saving Workflow

1. **Map before reading (`search --compact` / `outline`):**
   ```bash
   locrag search "authentication middleware" --compact --top 5
   locrag outline src/auth/service.py
   ```
2. **Fetch only the symbol or line slice you need (`get`):**
   Pass `--raw` when you need exact verbatim text for file edits:
   ```bash
   locrag get src/auth/service.py --symbol verify_token --raw
   locrag get src/auth/service.py:120-165 --raw
   ```
3. **Trace callers across the repository (`refs`):**
   ```bash
   locrag refs verify_token --dir src
   ```
4. **Use raw file reading only when:** a file is small (`<= 150` lines), you are reading a targeted `<= 150`-line slice, the file is non-code, or you need a full-file rewrite.

---

## Optional `.locrag/config.json`

```json
{
  "respect_gitignore": true,
  "max_file_kb": 256,
  "include_extensions": [],
  "exclude_extensions": [],
  "include_dirs": [],
  "exclude_dirs": ["public/hot", "storage/app/public"],
  "exclude_globs": ["*.generated.ts"],
  "symbol_rules": {
    ".mylang": {
      "mode": "brace",
      "hash_comments": true,
      "patterns": [
        { "kind": "module", "container": true, "regex": "^\\s*module\\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)" },
        { "kind": "fun", "regex": "^\\s*fn\\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\\s*\\(" }
      ]
    }
  }
}
```

Supported `symbol_rules.<ext>.mode` engines: `"brace"`, `"indent"`, and `"line"`.

---

## Command Reference

- `locrag bench [--path DIR]`: Measure raw reads vs `locrag` token savings on a repo.
- `locrag scan [--path DIR] [--write-config]`: Instant repository profile (0 embeddings).
- `locrag index [--path DIR] [--reindex] [--if-online] [--keyword-only]`: Incremental SQLite + FTS5 + optional embedding indexer.
- `locrag search "query" [--mode hybrid|vector|keyword] [--ext] [--dir] [--compact] [--full] [--raw] [--max-lines 35] [--no-sync]`: Hybrid RRF or 0-latency keyword search.
- `locrag outline [target] [--path DIR] [--ext .py,.ts] [--props]`: Disk symbol outline with line ranges.
- `locrag get <target> [--symbol NAME] [--lines START-END | File:start-end] [--raw] [--context N] [--max-lines 250] [--all]`: Exact symbol or slice retrieval with word-match fallback.
- `locrag refs <symbol> [--ext] [--dir] [--context N] [--limit 30] [--substring]`: Cross-file references with enclosing symbol owner.
- `locrag status [--path DIR] [--wake]`: Provider, vector engine, and index health check.
- `locrag stats [--reset] [--json]`: Local cumulative token-savings summary card.
- `locrag setup`: Interactive provider setup (`ollama`, `ollama-wsl`, `openai-compat`, `none`).
- `locrag mcp`: Start the optional stdio JSON-RPC 2.0 MCP server.

---

## Storage & Git Safety

- Project index and config live in `<project>/.locrag/`.
- Keep `.locrag/` in `.gitignore`.
