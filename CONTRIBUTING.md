# Contributing to locrag

Thank you for helping improve `locrag`.

## Development Setup

Requirements:

- Python 3.10+ (standard library only; `numpy` is optional)
- Node.js 20.12+ (for the `npx locrag` installer and MCP launcher)
- Git

Clone the repository and run the full check suite locally:

```bash
git clone https://github.com/bagas39/locrag.git
cd locrag
```

### Run Python Tests

```bash
# macOS / Linux
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Windows PowerShell
$env:PYTHONPATH="src"; python -m unittest discover -s tests -v
```

### Run Node Installer Tests

```bash
node --test tests/test_node_installer.mjs
```

### Sync the Standalone Skill Bundle & Run Hygiene Checks

`src/locrag/` is the single source of truth for the Python engine. Whenever you edit files in `src/locrag/`, sync them into `skills/locrag/scripts/locrag/`:

```bash
python scripts/sync_skill_bundle.py
python scripts/sync_skill_bundle.py --check
python scripts/check_repo.py
```

### Re-run the Token Benchmark

```bash
python bench/benchmark.py
```

## Pull Request Guidelines

1. Keep `locrag` free of mandatory third-party dependencies in both Python and Node.js.
2. Add or update unit tests for any new language rule, search mode, hook behavior, or installer target.
3. Run `scripts/sync_skill_bundle.py`, `scripts/check_repo.py`, Python tests, and Node tests before opening a PR.
4. Keep documentation and comments concise and factual.

## License

`locrag` is licensed under **GPL-3.0-only** (`LICENSE`). By submitting a contribution, you agree that your contribution will be licensed under GPL-3.0-only.
