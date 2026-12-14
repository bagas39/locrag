# Security Policy

## Reporting a Vulnerability

Please report security vulnerabilities privately through GitHub Security Advisories:

- <https://github.com/bagas39/locrag/security/advisories/new>

Do **not** open public GitHub issues for unpatched vulnerabilities. Include steps to reproduce, affected version, and potential impact. Maintainers aim to acknowledge reports within 72 hours.

## Supported Versions

| Version | Supported |
|---|---|
| `1.0.x` | Yes |

## Security Model & Boundaries

- **Local-only storage:** `locrag` stores file hashes, line ranges, symbol metadata, and embeddings in `<project>/.locrag/codebase.db` (SQLite). It sends zero telemetry.
- **No secret storage:** When using `openai-compat`, `~/.locrag/config.json` stores only the environment variable name (for example `OPENAI_API_KEY`), never raw API keys.
- **Untrusted repository content:** Indexed source files, `.gitignore`, and per-project `.locrag/config.json` files are parsed as data only. `locrag` never executes code or shell commands read from indexed repositories.
- **Home/root guard:** `locrag` refuses to index the user home directory or filesystem root.
- **Hook safety:** Lifecycle hooks (`pre-read`, `post-write`) fail open on malformed input or unexpected errors so normal editor workflows are never deadlocked.
