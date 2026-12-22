<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/bagas39/locrag/main/assets/locrag-banner-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/bagas39/locrag/main/assets/locrag-banner-light.svg">
    <img src="https://raw.githubusercontent.com/bagas39/locrag/main/assets/locrag-banner-light.svg" alt="locrag" width="100%" />
  </picture>
</p>

<div align="center">

# locrag

`npx locrag` · `npx locrag bench`

[Demo](#live-demo) · [Try in 3s](#try-in-3-seconds--install) · [Benchmark](#before-and-after-token-benchmark) · [Compare](#how-locrag-compares) · [Guide](GUIDE.md) · [Roadmap](ROADMAP.md) · [FAQ](#faq)

[![License: GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-0F766E?style=flat-square)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Node.js 20.12+](https://img.shields.io/badge/Node.js-20.12%2B-339933?style=flat-square&logo=nodedotjs&logoColor=white)](package.json)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero%20required-1E293B?style=flat-square)](pyproject.toml)
[![locrag MCP server](https://glama.ai/mcp/servers/bagas39/locrag/badges/score.svg)](https://glama.ai/mcp/servers/bagas39/locrag)

</div>

---

**locrag** is a local codebase RAG engine, agent skill, CLI, and optional stdio MCP server for AI coding agents. It keeps indexing and retrieval on your own machine with local embeddings (0 cloud tokens) and falls back automatically to zero-dependency SQLite FTS5 keyword search, symbol outlines, exact function slices, and cross-file references on low-RAM laptops or without Ollama.

## Live Demo

Running `locrag bench`, hybrid semantic `search`, and cross-file `dupes` locally on [`vitejs/vite`](https://github.com/vitejs/vite) ($0.00 cloud cost):

https://github.com/user-attachments/assets/d7434c75-0ca2-4607-9efd-72d1865626ef

## Before and After: Token Benchmark

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/bagas39/locrag/main/assets/locrag-compare-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/bagas39/locrag/main/assets/locrag-compare-light.svg">
    <img src="https://raw.githubusercontent.com/bagas39/locrag/main/assets/locrag-compare-light.svg" alt="locrag token benchmark before and after" width="100%" />
  </picture>
</p>

Measured directly on this repository by `locrag bench` (`bench/benchmark.py`):

<!-- BENCHMARK_TABLE_START -->
Benchmark target: `locrag` (61 source files) | Estimator: `ceil(chars / 4) approx`

| Task | Raw File Reads | With `locrag` | Tokens Before | Tokens After | Saved |
|---|---|---|---:|---:|---:|
| 1. Repo orientation | File tree + root manifests | `locrag scan` | 5,672 | 234 | 95.9% |
| 2. Map large module (search.py) | Full `read_file` | `locrag outline` | 9,924 | 268 | 97.3% |
| 3. Fetch `run_index` before edit | Full `read_file` | `locrag get --symbol --raw` | 9,924 | 202 | 98.0% |
| 4. Trace callers (`ProjectConfig`) | Read all 5 matching files | `locrag refs ProjectConfig --dir src` | 26,678 | 585 | 97.8% |
| 5. Locate implementation (`search --compact`) | Read top 3 candidate files | `locrag search --compact --dir src` | 14,015 | 304 | 97.8% |
| **Total across workflow** | - | - | **66,213** | **1,593** | **97.6%** |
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

### Local Semantic RAG Benchmark (Ollama `qwen3-embedding:0.6b`, $0.00 Cloud Cost)

Measured locally on an NVIDIA GeForce RTX 4060 Laptop GPU via WSL2 Ollama (`qwen3-embedding:0.6b`, 1024 dimensions, 32K context):

| Repository | Commit | Files Indexed | Chunks | Index Time | SQLite DB | Cloud Cost |
|---|---|---:|---:|---:|---:|---:|
| `locrag` (this repo) | working tree | 76 | 704 | 53.03s | 4.25 MB | $0.00 |
| [`vitejs/vite`](https://github.com/vitejs/vite) (`packages/vite/src`) | `c271288` | 573 | 3,404 | 218.18s | 18.84 MB | $0.00 |

Conceptual intent queries where the exact phrase does not exist verbatim in source (`grep` / `rg` returns 0 matches):

| Query (paraphrased intent) | Scope | Literal `grep` | Keyword-Only (FTS5) | Hybrid Local Ollama (`qwen3-embedding:0.6b`) |
|---|---|---:|---|---|
| `"strip null bytes from windows utf16 command output"` | `locrag` (`src`) | 0 matches | Missed top 3 (`insights.py` #1) | **#1** `detect_wsl_distros` (`358.0ms`, Vec `0.441`) |
| `"pre-bundle third party commonjs dependencies using esbuild"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | #1 `optimizer/index.ts` (`11.3ms`) | **#1** `optimizer/index.ts` (`350.2ms`, Vec `0.677`) |
| `"propagate hot module reload updates to connected browser clients"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | #3 `hmr.ts` (`bundledDev.ts` #1-#2) | **#1-#3** all `hmr.ts` (`updateModules`, `handleHMRUpdate`, `322.6ms`, Vec `0.680`) |
| `"invalidate cached dependency graph nodes after file edit"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | Missed top 3 (`invokeMethods.ts` #1) | **#1** `HMRContext.invalidate` + **#2** `BundledDevHMRContext.invalidate` (`433.9ms`) |
| `"forward dev server requests to backend api proxy"` | `vitejs/vite` (`packages/vite/src`) | 0 matches | #1 `ProxyOptions` type (`10.1ms`) | **#1** `proxyMiddleware` implementation (`241.2ms`, Vec `0.568`) |

Across all 5 conceptual queries on `packages/vite/src`, hybrid search averaged `332.0ms` per query at `$0.00` cloud cost. Note: `locrag` automatically applies model-family task instructions (`qwen3-embedding`, `nomic-embed-text`, `embeddinggemma-2`, `bge-m3`, `e5`) and strips line-number noise from chunk headers.

## Try in 3 Seconds & Install

### 1. Test on Your Own Repo First (Read-Only, Zero Setup)

Run `bench` inside any repository to measure how many tokens `locrag` saves on your actual code:

```bash
npx locrag bench
```

You can also run any `locrag` command directly through `npx locrag` (`scan`, `context`, `dupes`, `similar`, `map`, `find`, `outline`, `get`, `refs`, `search`, `stats`) without installing a separate Python package first.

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
- **Optional stdio MCP server** (`locrag mcp` or `node .claude-plugin/mcp-launcher.mjs`): exposes 12 tools (`locrag_scan`, `locrag_map`, `locrag_find`, `locrag_outline`, `locrag_get`, `locrag_refs`, `locrag_search`, `locrag_context`, `locrag_dupes`, `locrag_index`, `locrag_status`, and `locrag_stats`).

## Why locrag Beats Plain `grep`

Exact string search misses paraphrased intent, and pure keyword matching can rank unrelated files higher when generic words match comments. Below is verbatim output from this repository using local Ollama (`qwen3-embedding:0.6b`):

```text
$ rg -n "strip null bytes from windows utf16 command output" src/
(0 matches)

# --mode keyword misses detect_wsl_distros in top 3 (ranks insights.py, db.py, cli.py)
$ locrag search "strip null bytes from windows utf16 command output" --mode hybrid --compact --dir src --top 2

=== locrag search (HYBRID) for: 'strip null bytes from windows utf16 command output' ===

[1] src/locrag/embeddings.py:41-66 [detect_wsl_distros] (RRF: 0.0155 | Vec: 0.440 | BM25: 0.899)
    41 | def detect_wsl_distros() -> list[str]:
    42 |     """List installed Windows Subsystem for Linux distributions cleanly (UTF-16LE safe)."""
    43 |     if os.name != "nt":

[2] src/locrag/vectors.py:45-53 [is_zero_blob] (RRF: 0.0142 | Vec: 0.371 | BM25: 0.772)
    45 | def is_zero_blob(blob: bytes | None) -> bool:
    46 |     if not blob:
    47 |         return True
```

If Ollama or LM Studio is offline, `locrag search` falls back automatically to zero-dependency SQLite FTS5 `--mode keyword` (`0` cloud tokens in both modes).

## Beyond `grep`: What Local Embeddings Unlock (`dupes`, `similar`, `context`)

Once your local chunk vectors sit in SQLite, `locrag` unlocks semantic workflows that exact text search and AST outlines cannot replicate, with zero extra Ollama calls:

1. **Cross-File Duplicate Logic Detection (`locrag dupes` / `locrag similar`)**: Spots near-duplicate functions even when function names, parameters, and files are completely different:
   ```text
   # On this repo (21.4ms, 0 extra Ollama calls, $0.00 cloud):
   [1] Similarity: 0.903 | src/locrag/benchmark.py:28-31 [count_tokens] <-> src/locrag/stats.py:26-29 [estimate_tokens]
   [3] Similarity: 0.839 | src/locrag/config.py:161-172 [resolve_storage_dir] <-> src/locrag/hooks.py:40-47 [_storage_dir_for_workspace]

   # On vitejs/vite core packages/vite/src (159.0ms, 2,646 chunks scanned, $0.00 cloud):
   [5] Similarity: 0.978 | packages/vite/src/node/server/hmr.ts:908-967 [isNodeWithinCircularImports] <-> packages/vite/src/shared/bundledDevHmr.ts:232-291 [BundledDevHMRClient.isNodeWithinCircularImports]
   ```
2. **1-Shot Investigation Pack (`locrag context`)**: Combines top semantic matches, module symbol outlines, and cross-file callers in one call (actual output on `vitejs/vite`):
   ```text
   $ locrag context "propagate hot module reload updates to connected browser clients" --top 3
   === locrag context (HYBRID) for: 'propagate hot module reload updates to connected browser clients' ===

   ## 1. Top Matches
   [1] packages/vite/src/node/server/hmr.ts:684-743 [updateModules] (RRF: 0.0162 | Vec: 0.680)
   [2] packages/vite/src/node/server/hmr.ts:734-793 [updateModules] (RRF: 0.0158 | Vec: 0.670)
   [3] packages/vite/src/node/server/hmr.ts:611-670 [handleHMRUpdate] (RRF: 0.0147 | Vec: 0.666)

   ## 2. File Outlines (Matched Files)
   - packages/vite/src/node/server/hmr.ts (1194 lines): L48 WsOptions, L58 HmrOptions, ... (+25 more)

   ## 3. Cross-File Callers
   - updateModules:
     packages/vite/src/node/server/environment.ts:316 [DevEnvironment.reloadModule] | updateModules(this, module.file, [module], monotonicDateNow())
     packages/vite/src/node/server/environment.ts:379 [DevEnvironment.invalidateModule] | updateModules(
   - handleHMRUpdate:
     packages/vite/src/node/server/index.ts:1011 [setupWatcherListeners] | await handleHMRUpdate(type, file, server)
   ```

## Side-by-Side Workflow

| Without `locrag` | With `locrag` |
|:--|:--|
| Agent reads entire `search.py` module completely just to inspect `run_get` signature and lines. | `locrag outline src/locrag/search.py` or `locrag find run_get` returns exact ranges in seconds. |
| Agent re-reads whole files across 3 modules to inspect related helpers and callers. | `locrag refs ProjectConfig --dir src` lists every call site with its enclosing owner. |
| Agent fires 3 separate file reads for multiple functions in one file. | `locrag get src/locrag/vectors.py --symbols average_unit_vectors,pairwise_cosine_above --raw` fetches them in 1 batch call. |

```text
$ locrag outline src/locrag/vectors.py
=== src/locrag/vectors.py (234 lines) ===
L15-16  def has_numpy() -> bool
L19-26  def pack_vector(vec: Sequence[float]) -> bytes
L29-36  def unpack_vector(blob: bytes | None) -> list[float]
L39-42  def zero_vector(dim: int) -> list[float]
L45-53  def is_zero_blob(blob: bytes | None) -> bool
L56-79  def _cosine_pure_python(blobs: Sequence[bytes], query_vec: Sequence[float]) -> list[float]
L82-117  def cosine_similarities(blobs: Sequence[bytes], query_vec: Sequence[float]) -> list[float]
L120-155  def average_unit_vectors(blobs: Sequence[bytes]) -> list[float]
L158-234  def pairwise_cosine_above(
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
| **macOS** (Apple Silicon / Intel) | `ollama` | 0 | Native Ollama (`qwen3-embedding:0.6b` default + smart auto-detect) |
| **Linux** | `ollama` | 0 | Native Ollama service (`bge-m3`, `embeddinggemma-2`, `nomic-embed-text` supported) |
| **Windows (Native)** | `ollama` | 0 | Native Ollama for Windows |
| **Windows (WSL2 GPU)** | `ollama-wsl` | 0 | Auto-detects installed WSL distros (no hardcoded distro) |
| **LM Studio / llama.cpp / vLLM** | `openai-compat` | 0 (local) / optional | Any `/v1/embeddings` + `/v1/chat/completions` endpoint |
| **Low-RAM / No Ollama** | `none` | 0 | Instant `scan`, `map`, `find`, `outline`, `get`, `refs`, and FTS5 `keyword` search |

## Commands Overview

| Command | Purpose | Requires Embeddings? |
|---|---|---|
| `locrag bench` | Measure raw reads vs `locrag` token savings on any repo | No |
| `locrag scan` | ~15-line repository profile & language coverage | No |
| `locrag index` | Smart 2-layer SQLite + FTS5 + lazy vector backfill (`--embed`, `--keyword-only`) | Optional |
| `locrag context "<task>"` | 1-shot investigation pack (matches + outlines + callers) | Auto-falls back to keyword |
| `locrag dupes` / `similar` | Cross-file near-duplicate code detector & similarity search (`$0.00`) | Uses stored SQLite vectors |
| `locrag search "query"` | Hybrid RRF (`--mode hybrid`) or `--mode keyword` | Auto-falls back to keyword |
| `locrag map` / `find` | 1-screen repository symbol map & global definition lookup | No |
| `locrag outline <file>` | Classes, functions, sections, and line ranges | No |
| `locrag get <file> --symbols a,b` | Single or batch function/slice retrieval (`--raw` for edits) | No |
| `locrag refs <symbol>` | Cross-file call sites with enclosing owner symbol | No |
| `locrag stats` | Local cumulative token-savings summary card | No |
| `locrag status` | Provider, vector engine, pending vectors, and index health | No |
| `locrag setup` | Reconfigure provider (`ollama`, `ollama-wsl`, `openai-compat`, `none`) | No |

## Opt-In Lifecycle Hooks

The installer (`npx locrag --hooks`) can wire lightweight fail-open hooks for **Claude Code** and **Antigravity**:

- **`pre-read`**: Guides raw file reads on source files larger than 150 lines toward `locrag outline` / `locrag get` (allows small files, slices `<= 150` lines, and non-code files).
- **`post-write`**: Spawns a debounced background worker (`locrag index --if-online`) after edits that always keeps Layer 1 (`symbols` + `FTS5`) updated in milliseconds and backfills Layer 2 vectors whenever your embedding server is already online.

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

<!-- mcp-name: io.github.bagas39/locrag -->
