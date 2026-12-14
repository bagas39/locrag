---
name: locrag
description: >-
  MUST use before reading large source files (>150 lines), investigating unfamiliar codebases,
  auditing semantic duplicate logic, or tracing cross-file references. Routes natural-language
  discovery and duplication checks through local embeddings (context, dupes, similar, search)
  and targeted code reads/edits through instant 0-Ollama tools (find, map, outline, get, refs).
---

# locrag: Local Codebase RAG

`locrag` helps AI coding agents navigate repositories across any language (Python, JS/TS, Kotlin, Java, PHP/Blade, Go, Rust, C/C++, C#, Dart, GDScript, Vue/Svelte, Swift, Ruby, SQL, Markdown, TOML, or custom rules) without full-file context bloat.

- **2-Layer Sync:** Layer 1 (`files`, `symbols`, SQLite `FTS5`) always updates in milliseconds with zero external services; Layer 2 (`qwen3-embedding:0.6b` default, auto-detect `embeddinggemma-2`/`bge-m3`/`nomic-embed-text`) backfills missing chunk vectors at `$0.00` cloud cost whenever Ollama or LM Studio is active.
- **0-Ollama Fallback:** `scan`, `map`, `find`, `outline`, `get`, `refs`, and `search --mode keyword` always run deterministically on CPU.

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
   locrag map --dir src
   ```
2. **Build the local 2-layer index:**
   ```bash
   locrag index
   ```
   - If Ollama or LM Studio is online, Layer 1 + Layer 2 vectors build automatically.
   - If offline, Layer 1 (symbols + FTS5) still saves cleanly and pending chunks can be embedded anytime via `locrag index --embed`.
   - For permanently zero-embedding machines: `locrag index --keyword-only`.

---

## Two-Lane Daily Workflow

### Lane 1: Unknown Code, Bug Triage & Semantic Audits (Use Local Embeddings)

Enter through semantic vectors when you do not yet know the exact symbol names, or when checking for duplicate implementations before writing new code:

1. **1-shot investigation pack (matches + outlines + callers):**
   ```bash
   locrag context "token refresh fails when clock skew exceeds threshold" --dir src
   ```
2. **Audit near-duplicate logic or find similar implementations (0 extra Ollama calls):**
   ```bash
   locrag dupes --threshold 0.85 --dir src
   locrag similar src/auth/service.py:verify_token
   ```
3. **Hybrid conceptual + lexical search:**
   ```bash
   locrag search "authentication middleware" --compact --top 5
   ```

### Lane 2: Known File or Symbol Reads & Edits (Instant 0-Ollama)

Once you know the target module or symbol name, stay on deterministic tools:

1. **Locate definitions or inspect module outlines:**
   ```bash
   locrag find verify_token --dir src
   locrag outline src/auth/service.py
   ```
2. **Batch-fetch exact symbols verbatim (`--raw`) before editing:**
   ```bash
   locrag get src/auth/service.py --symbols verify_token,refresh_session --raw
   locrag get src/auth/service.py:120-165 --raw
   ```
3. **Verify cross-file callers before refactoring:**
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
  "symbol_rules": {}
}
```

Supported `symbol_rules.<ext>.mode` engines: `"brace"`, `"indent"`, and `"line"`.

---

## Command Reference

- `locrag bench [--path DIR]`: Measure raw reads vs `locrag` token savings on a repo.
- `locrag scan [--path DIR] [--write-config]`: Instant repository profile (0 embeddings).
- `locrag index [--path DIR] [--reindex] [--if-online] [--keyword-only] [--embed]`: 2-layer SQLite + FTS5 + lazy vector backfill.
- `locrag context "<task>" [--top 5] [--mode hybrid|vector|keyword] [--ext] [--dir] [--max-refs 8]`: 1-shot investigation pack.
- `locrag dupes [--threshold 0.85] [--top 15] [--ext] [--dir] [--same-file]`: Cross-file near-duplicate code detector using stored vectors.
- `locrag similar <target> [--top 5] [--ext] [--dir]`: Find code blocks semantically closest to `file.py:symbol` or `symbol`.
- `locrag search "query" [--mode hybrid|vector|keyword] [--ext] [--dir] [--compact] [--full] [--raw] [--max-lines 35] [--no-sync]`: Hybrid RRF or 0-latency keyword search.
- `locrag map [--dir] [--ext] [--max-files 40]`: 1-screen repository symbol map (0-Ollama).
- `locrag find <symbol> [--kind] [--dir] [--ext] [--limit 30]`: Global symbol definition lookup (0-Ollama).
- `locrag outline [target] [--path DIR] [--ext .py,.ts] [--props]`: Disk symbol outline with line ranges.
- `locrag get <target> [--symbol NAME | --symbols a,b] [--lines START-END | File:start-end] [--raw] [--context N] [--max-lines 250] [--all]`: Exact single/batch symbol or slice retrieval.
- `locrag refs <symbol> [--ext] [--dir] [--context N] [--limit 30] [--substring]`: Cross-file references with enclosing symbol owner.
- `locrag status [--path DIR] [--wake]`: Provider, vector engine, pending embeddings, and index health check.
- `locrag stats [--reset] [--json]`: Local cumulative token-savings summary card.
- `locrag setup`: Interactive provider setup (`ollama`, `ollama-wsl`, `openai-compat`, `none`).
- `locrag mcp`: Start the optional stdio JSON-RPC 2.0 MCP server (12 tools).

---

## Storage & Git Safety

- Project index and config live in `<project>/.locrag/`.
- Keep `.locrag/` in `.gitignore`.
