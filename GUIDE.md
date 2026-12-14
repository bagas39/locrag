# locrag User Guide

This guide covers installation, provider setup per operating system, per-project customization, lifecycle hooks, MCP configuration, updating, and removal.

## 1. Install, Update, and Remove

### Interactive Installer (`npx locrag`)

Benchmark token savings in your repository right away without installing anything:

```bash
npx locrag bench
```

You can also run any command directly through `npx locrag` (`scan`, `context`, `dupes`, `similar`, `map`, `find`, `outline`, `get`, `refs`, `search`, `stats`), or install `locrag` into the current project or globally across detected agents:

```bash
npx locrag
```

Useful flags:

- `--scope project|global`
- `--agents claude,antigravity,cursor,codex,opencode,cline,copilot,gemini-cli` (or `all`)
- `--provider ollama|ollama-wsl|openai-compat|none`
- `--wsl-distro <name>`
- `--hooks` / `--no-hooks`
- `--dry-run`

Update existing installations:

```bash
npx locrag --update
```

Remove all installed `locrag` skills, rules, fenced pointer blocks, and hooks:

```bash
npx locrag --uninstall
```

### Agent Skill Paths

| Agent | Project Scope | Global Scope |
|---|---|---|
| Claude Code | `.claude/skills/locrag` | `~/.claude/skills/locrag` |
| Antigravity | `.agents/skills/locrag` | `~/.gemini/config/skills/locrag` |
| Cursor | `.cursor/skills/locrag` | `~/.cursor/skills/locrag` |
| Codex | `.agents/skills/locrag` | `~/.codex/skills/locrag` |
| OpenCode | `.agents/skills/locrag` | `~/.config/opencode/skills/locrag` |
| Cline | `.cline/skills/locrag` | `~/.cline/skills/locrag` |
| GitHub Copilot | `.agents/skills/locrag` | `~/.copilot/skills/locrag` |
| Gemini CLI | `.agents/skills/locrag` | `~/.gemini/skills/locrag` |

## 2. Provider Setup by OS & Hardware

Run `locrag setup` anytime to switch providers. Settings are saved to `~/.locrag/config.json` (override path with `LOCRAG_CONFIG_PATH` or `LOCRAG_HOME`).

### macOS & Linux (Native Ollama)

1. Install Ollama and pull a recommended code/multilingual embedding model (default: `qwen3-embedding:0.6b`; `bge-m3`, `embeddinggemma-2`, and `nomic-embed-text` are also auto-detected with automatic model-family task prefixes):
   ```bash
   ollama pull qwen3-embedding:0.6b
   ```
2. Configure `locrag`:
   ```bash
   locrag setup --provider ollama --embed-model qwen3-embedding:0.6b
   ```

### Windows (Native Ollama)

```powershell
ollama pull qwen3-embedding:0.6b
locrag setup --provider ollama --embed-model qwen3-embedding:0.6b
```

### Windows (Ollama inside WSL2)

If your GPU Ollama server lives inside WSL2:

```powershell
locrag setup --provider ollama-wsl --wsl-distro Ubuntu --embed-model qwen3-embedding:0.6b
```

Leave `--wsl-distro` empty to use your default WSL distribution. `locrag status --wake` wakes WSL on demand.

### LM Studio / llama.cpp / vLLM / OpenAI-Compatible

```bash
locrag setup \
  --provider openai-compat \
  --openai-base-url http://127.0.0.1:1234/v1 \
  --openai-embed-model text-embedding-nomic-embed-text-v1.5 \
  --openai-api-key-env OPENAI_API_KEY
```

`locrag` stores only the environment variable name (`openai_api_key_env`), never your API key value.

### Low-RAM / Zero-Ollama Mode

```bash
locrag setup --provider none
```

All disk and FTS5 tools (`scan`, `map`, `find`, `outline`, `get`, `refs`, `search --mode keyword`, `index --keyword-only`) remain active with zero background RAM usage. Note on 2-layer sync: `locrag index` always updates Layer 1 (`symbols` + `FTS5`) immediately and backfills Layer 2 vectors for any `NULL` chunks when your provider is online (or later via `locrag index --embed`).

## 3. Per-Project Customization (`.locrag/config.json`)

Initialize a starter config in any repo:

```bash
locrag scan --write-config
```

Fields:

- `respect_gitignore` (bool, default `true`): honor `.gitignore` rules including negation (`!`) and `**`.
- `max_file_kb` (int, default `256`): skip oversized generated bundles.
- `include_extensions`, `exclude_extensions`: filter indexed extensions.
- `include_dirs`, `exclude_dirs`, `exclude_globs`: restrict or exclude paths.
- `replace_defaults` (bool, default `false`): replace built-in ignore lists instead of extending them.
- `symbol_rules`: custom regex definitions using `brace`, `indent`, or `line` engines.
- `embedding`: optional per-project provider/model overrides.

## 4. Optional Stdio MCP Server

To connect `locrag` as an MCP server in Cursor, Claude Desktop, or other MCP hosts:

```json
{
  "mcpServers": {
    "locrag": {
      "command": "locrag-mcp"
    }
  }
}
```

Or without global installation, pointing at your cloned repo:

```json
{
  "mcpServers": {
    "locrag": {
      "command": "node",
      "args": ["/path/to/locrag/.claude-plugin/mcp-launcher.mjs"]
    }
  }
}
```

## 5. Token-Savings Tracking (`locrag stats`)

`locrag` records cumulative estimated token savings per query locally in `~/.locrag/stats.json` (respecting `LOCRAG_HOME` or `LOCRAG_STATS_PATH`). Nothing leaves your machine.

- View summary card: `locrag stats`
- Export raw JSON: `locrag stats --json`
- Clear history: `locrag stats --reset`
- Disable tracking completely: set `LOCRAG_NO_STATS=1` in your environment.
