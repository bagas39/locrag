<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/locrag-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/locrag-banner-light.svg">
    <img src="assets/locrag-banner-light.svg" alt="locrag" width="100%" />
  </picture>
</p>

<div align="center">

# locrag

`npx locrag` · `npx locrag bench`

[Try in 3s](#try-in-3-seconds--install) · [Benchmark](#before-and-after-token-benchmark) · [Compare](#how-locrag-compares) · [Guide](GUIDE.md) · [Roadmap](ROADMAP.md) · [FAQ](#faq)

[![License: GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-0F766E?style=flat-square)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Node.js 20.12+](https://img.shields.io/badge/Node.js-20.12%2B-339933?style=flat-square&logo=nodedotjs&logoColor=white)](package.json)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero%20required-1E293B?style=flat-square)](pyproject.toml)

</div>

---

**locrag** is a local codebase RAG engine, agent skill, CLI, and optional stdio MCP server for AI coding agents. It keeps indexing and retrieval on your own machine with local embeddings (0 cloud tokens) and falls back automatically to zero-dependency SQLite FTS5 keyword search, symbol outlines, exact function slices, and cross-file references on low-RAM laptops or without Ollama.

## Before and After: Token Benchmark

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/locrag-compare-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/locrag-compare-light.svg">
    <img src="assets/locrag-compare-light.svg" alt="locrag token benchmark before and after" width="100%" />
  </picture>
</p>

Measured directly on this repository by `locrag bench` (`bench/benchmark.py`):

<!-- BENCHMARK_TABLE_START -->
Benchmark target: `locrag` (58 source files) | Estimator: `ceil(chars / 4) approx`

| Task | Raw File Reads | With `locrag` | Tokens Before | Tokens After | Saved |
|---|---|---|---:|---:|---:|
| 1. Repo orientation | File tree + root manifests | `locrag scan` | 4,802 | 228 | 95.3% |
| 2. Map large module (search.py) | Full `read_file` | `locrag outline` | 9,641 | 268 | 97.2% |
| 3. Fetch `run_ask` before edit | Full `read_file` | `locrag get --symbol --raw` | 9,641 | 407 | 95.8% |
| 4. Trace callers (`ProjectConfig`) | Read all 4 matching files | `locrag refs ProjectConfig --dir src` | 20,556 | 413 | 98.0% |
| 5. Locate implementation (`search --compact`) | Read top 2 candidate files | `locrag search --compact --dir src` | 3,755 | 289 | 92.3% |
| **Total across workflow** | - | - | **48,395** | **1,605** | **96.7%** |
<!-- BENCHMARK_TABLE_END -->

### Real-World Open-Source Benchmarks

Same 5-task workflow measured cold (no pre-built index, zero Ollama) on shallow clones of three large open-source codebases:

| Repository | Commit | Language | Files | Tokens Before | Tokens After | Saved |
|---|---|---|---:|---:|---:|---:|
| [`fastapi/fastapi`](https://github.com/fastapi/fastapi) | `37949d8` | Python | 3,092 | 3,399,346 | 2,860 | 99.9% |
| [`vitejs/vite`](https://github.com/vitejs/vite) | `c271288` | TypeScript | 2,863 | 212,254 | 1,170 | 99.4% |
| [`laravel/framework`](https://github.com/laravel/framework) | `14ff938` | PHP | 3,507 | 816,640 | 6,709 | 99.2% |

Reproduce on any repo:

```bash
git clone --depth 1 https://github.com/vitejs/vite.git && npx locrag bench --path vite
```

### Local Semantic RAG Benchmark (Ollama `nomic-embed-text`, $0.00 Cloud Cost)

Measured locally on an NVIDIA GeForce RTX 4060 Laptop GPU via WSL2 Ollama (`nomic-embed-text:latest`, 768 dimensions):

| Repository | Commit | Files Indexed | Chunks | Index Time | SQLite DB | Cloud Cost |
|---|---|---:|---:|---:|---:|---:|
| `locrag` (this repo) | working tree | 74 | 615 | 13.88s | 3.28 MB | $0.00 |
| [`vitejs/vite`](https://github.com/vitejs/vite) | `c271288` | 2,832 | 8,667 | 212.72s | 41.57 MB | $0.00 |

Conceptual intent queries where the exact phrase does not exist verbatim in source (`grep` / `rg` returns 0 matches):

| Query (paraphrased intent) | Scope | Literal `grep` | Keyword-Only (FTS5) | Hybrid Local Ollama (RRF + Vec) |
|---|---|---:|---|---|
| `"strip null bytes from windows utf16 command output"` | `locrag` (`src`) | 0 matches | Missed top 3 (`db.py` #1) | **#1** `detect_wsl_distros` (`89.2ms`, Vec `0.559`) |
| `"stop the agent from reading huge files and suggest outline"` | `locrag` (`src`) | 0 matches | Missed top 3 (`indexer.py` #1) | **#2** `handle_pre_read` (`67.5ms`, Vec `0.565`) |
| `"propagate hot module reload updates to connected browser clients"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | #5 `hmr.ts` (`30.3ms`) | **#1-#3** `bundledDevHmr.ts` + `hmr.ts` (`199.0ms`) |
| `"invalidate cached dependency graph nodes after file edit"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | Missed top 5 (`invokeMethods.ts` #1) | **#2-#3** `HMRContext.invalidate` (`377.4ms`) |
| `"forward dev server requests to backend api proxy"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | #1 `proxy.ts` (`29.9ms`) | **#1** `proxy.ts` (`176.9ms`, RRF `0.0161`) |

Across all 5 conceptual queries on `packages/vite/src` (583 core TypeScript files inside the 2,832-file index), hybrid search averaged `248.5ms` per query at `$0.00` cloud cost. Note: when reading `hmr.ts` verbatim would cost `8,605` tokens (`1,194` lines), a `--compact --top 3` hybrid search returns the matching snippets in `211` tokens.

## Try in 3 Seconds & Install

### 1. Test on Your Own Repo First (Read-Only, Zero Setup)

Run `bench` inside any repository to measure how many tokens `locrag` saves on your actual code:

```bash
npx locrag bench
```

You can also run any `locrag` command directly through `npx locrag` (`scan`, `outline`, `get`, `refs`, `search`, `stats`) without installing a separate Python package first.

### 2. Install for Your Coding Agents

Interactive installer (detects your OS, Python runtime, Ollama/WSL/LM Studio, and installed agents):

```bash
npx locrag
```

Non-interactive example:

```bash
npx locrag --yes --scope project --agents claude,antigravity --provider ollama
```

### Other Install Paths

- **skills.sh directory**:
  ```bash
  npx skills add bagas39/locrag
  ```
- **Python CLI (`uvx` / `pipx`)**:
  ```bash
  uvx locrag bench
  pipx install locrag
  pipx install "locrag[fast]"   # optional NumPy acceleration
  ```
- **Claude Code plugin**:
  ```text
  /plugin marketplace add https://github.com/bagas39/locrag
  /plugin install locrag@locrag
  ```
- **Antigravity plugin**:
  ```bash
  agy plugin install https://github.com/bagas39/locrag
  ```
- **Cursor**: Add repository marketplace (`https://github.com/bagas39/locrag`) and install `locrag`.
- **Codex**:
  ```bash
  codex plugin marketplace add bagas39/locrag
  codex plugin add locrag@locrag
  ```
- **Optional stdio MCP server** (`locrag mcp` or `node .claude-plugin/mcp-launcher.mjs`): exposes `locrag_scan`, `locrag_outline`, `locrag_get`, `locrag_refs`, `locrag_search`, `locrag_index`, `locrag_status`, and `locrag_stats`.

## Why locrag Beats Plain `grep`

Exact string search misses intent when query words are paraphrased, and pure keyword ranking can misfire when common tokens (`output`, `command`, `windows`) match unrelated modules. Below is verbatim output from this repository comparing `rg`, `--mode keyword`, and `--mode hybrid` with local Ollama (`nomic-embed-text`):

```text
$ rg -n "strip null bytes from windows utf16 command output" src/
(0 matches)

$ locrag search "strip null bytes from windows utf16 command output" --mode keyword --compact --dir src --top 2

=== locrag search (KEYWORD) for: 'strip null bytes from windows utf16 command output' ===

[1] src/locrag/db.py:279-301 [CodebaseDatabase.load_all_chunks] (Score: 1.5000)
   279 |     def load_all_chunks(self, include_embeddings: bool = True) -> tuple[list[dict], list[bytes] | None]:
   280 |         cur = self.conn.cursor()
   281 |         cols = "id, file_path, start_line, end_line, symbol, content" + (", embedding" if include_embeddings else "")

[2] src/locrag/cli.py:1-28 (Score: 1.4800)
     1 | # SPDX-License-Identifier: GPL-3.0-only
     2 | # Copyright (C) 2026 bagas39
     3 | """Command-line interface for locrag."""

$ locrag search "strip null bytes from windows utf16 command output" --mode hybrid --compact --dir src --top 2

=== locrag search (HYBRID) for: 'strip null bytes from windows utf16 command output' ===

[1] src/locrag/embeddings.py:41-66 [detect_wsl_distros] (RRF: 0.0159 | Vec: 0.559 | BM25: 0.949)
    41 | def detect_wsl_distros() -> list[str]:
    42 |     """List installed Windows Subsystem for Linux distributions cleanly (UTF-16LE safe)."""
    43 |     if os.name != "nt":

[2] src/locrag/vectors.py:29-36 [unpack_vector] (RRF: 0.0156 | Vec: 0.531 | BM25: 0.924)
    29 | def unpack_vector(blob: bytes | None) -> list[float]:
    30 |     if not blob:
    31 |         return []
```

If Ollama or LM Studio is offline, `locrag search` falls back automatically to zero-dependency SQLite FTS5 `--mode keyword` (`0` cloud tokens in both modes).

## Side-by-Side Workflow

| Without `locrag` | With `locrag` |
|:--|:--|
| Agent reads 900-line `search.py` completely just to inspect `run_get` signature and lines. | `locrag outline src/locrag/search.py` returns the symbol map in ~25 lines. |
| Agent re-reads whole files across 3 modules to trace callers of `ProjectConfig`. | `locrag refs ProjectConfig --dir src` lists every call site with its enclosing function/class. |
| Agent dumps large files into context before making a 10-line edit. | `locrag get src/locrag/search.py --symbol run_get --raw` fetches only that function verbatim. |

```text
$ locrag outline src/locrag/vectors.py
=== src/locrag/vectors.py (117 lines) ===
L15-16  def has_numpy() -> bool
L19-26  def pack_vector(vec: Sequence[float]) -> bytes
L29-36  def unpack_vector(blob: bytes | None) -> list[float]
L39-42  def zero_vector(dim: int) -> list[float]
L45-53  def is_zero_blob(blob: bytes | None) -> bool
L56-79  def _cosine_pure_python(blobs: Sequence[bytes], query_vec: Sequence[float]) -> list[float]
L82-117  def cosine_similarities(blobs: Sequence[bytes], query_vec: Sequence[float]) -> list[float]
```

## Track Your Own Savings (`locrag stats`)

`locrag` records local-only cumulative token savings per query to `~/.locrag/stats.json` (zero telemetry; disable anytime with `LOCRAG_NO_STATS=1`):

```text
$ locrag stats
+-----------------------------------------------------+
|             locrag stats (local savings)            |
+-----------------------------------------------------+
| Queries recorded   :                              5 |
| Raw file baseline  :                  46,551 tokens |
| Returned by locrag :                   2,419 tokens |
| Tokens saved       :                 44,132 (94.8%) |
| Cloud embed cost   :                  $0.00 (local) |
+-----------------------------------------------------+
```

## How `locrag` Compares

| Feature | `locrag` | Raw `read_file` / `grep` | Docker / Cloud RAG | Tree-sitter MCP |
|---|---|---|---|---|
| **Setup** | 1 command (`npx locrag` or `uvx`) | Built-in | Docker, Postgres/Chroma, API keys | Native C bindings + MCP config |
| **Required dependencies** | None (Python 3.10+ stdlib + SQLite) | None | Containers + vector DB | `tree-sitter` native wheels |
| **Semantic search** | Local hybrid (embeddings + FTS5 RRF) | Exact text only | Yes (often cloud-billed) | Usually structural only |
| **Cloud embedding cost** | $0.00 (local) | N/A | Per-token API billing | N/A |
| **Low-RAM mode** | Yes (`--keyword-only` / `provider: none`) | Yes | Heavy container footprint | Moderate |
| **Cross-OS (Win/Mac/Linux)** | Native + Windows WSL auto-detect | Yes | Requires Docker | Varies by compiler/wheels |

## OS & Hardware Support

Run `locrag setup` (or `npx locrag`) to probe your machine and pick the best mode automatically:

| Environment | Provider Mode | Cloud Tokens Used | Notes |
|---|---|---|---|
| **macOS** (Apple Silicon / Intel) | `ollama` | 0 | Native Ollama at `127.0.0.1:11434` (`nomic-embed-text`) |
| **Linux** | `ollama` | 0 | Native Ollama service |
| **Windows (Native)** | `ollama` | 0 | Native Ollama for Windows |
| **Windows (WSL2 GPU)** | `ollama-wsl` | 0 | Auto-detects installed WSL distros (no hardcoded distro) |
| **LM Studio / llama.cpp / vLLM** | `openai-compat` | 0 (local) / optional | Any `/v1/embeddings` + `/v1/chat/completions` endpoint |
| **Low-RAM / No Ollama** | `none` | 0 | Instant `scan`, `outline`, `get`, `refs`, and FTS5 `keyword` search |

## Commands Overview

| Command | Purpose | Requires Embeddings? |
|---|---|---|
| `locrag bench` | Measure raw reads vs `locrag` token savings on any repo | No |
| `locrag scan` | ~15-line repository profile & language coverage | No |
| `locrag index` | Incremental SQLite + FTS5 + embedding index | Optional (`--keyword-only`) |
| `locrag search "query"` | Hybrid RRF (`--mode hybrid`) or `--mode keyword` | Auto-falls back to keyword |
| `locrag outline <file>` | Classes, functions, sections, and line ranges | No |
| `locrag get <file> --symbol <name>` | Exact function/slice retrieval (`--raw` for edits) | No |
| `locrag refs <symbol>` | Cross-file call sites with enclosing owner symbol | No |
| `locrag stats` | Local cumulative token-savings summary card | No |
| `locrag status` | Provider, vector engine, and stale-file health | No |
| `locrag setup` | Reconfigure provider (`ollama`, `ollama-wsl`, `openai-compat`, `none`) | No |

## Opt-In Lifecycle Hooks

The installer (`npx locrag --hooks`) can wire lightweight fail-open hooks for **Claude Code** and **Antigravity**:

- **`pre-read`**: Guides raw file reads on source files larger than 150 lines toward `locrag outline` / `locrag get` (allows small files, slices `<= 150` lines, and non-code files).
- **`post-write`**: Spawns a debounced background worker (`locrag index --if-online`) after edits so your index stays fresh without blocking turns.

## FAQ

**Does GPL-3.0 infect my proprietary codebase when I run `locrag` on it?**
**No.** Running `locrag` as a CLI, skill, or MCP server against a closed-source repository does not change your repository's license. `GPL-3.0-only` applies only if you modify and redistribute `locrag` itself, requiring forks and derivative builds to remain open source with original copyright preserved.

**Do I need Ollama or a GPU to use `locrag`?**
No. `bench`, `scan`, `outline`, `get`, `refs`, and `search --mode keyword` run using only Python's standard library and SQLite FTS5. Local embeddings via Ollama or LM Studio can be enabled anytime with `locrag setup`.

## Contributing & Security

- Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.
- Community standards are defined in [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- Report security issues privately via [GitHub Security Advisories](https://github.com/bagas39/locrag/security/advisories/new) ([SECURITY.md](SECURITY.md)).

## License

`GPL-3.0-only` (see [LICENSE](LICENSE)). Copyright (C) 2026 `bagas39`.
