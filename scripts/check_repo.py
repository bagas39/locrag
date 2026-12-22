#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Automated repository hygiene, version consistency, license, and privacy checks."""

import json
from pathlib import Path
import re
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATTERNS = [
    ("Windows user path", re.compile(r"[A-Za-z]:[\\/]Users[\\/][A-Za-z0-9._-]+")),
    ("POSIX user path", re.compile(r"(?:^|[\s'\"(])/(?:Users|home)/[A-Za-z0-9._-]+")),
    ("personal email", re.compile(r"[A-Za-z0-9._%+-]+@(?:gmail|yahoo|outlook|hotmail|icloud)\.com", re.IGNORECASE)),
]


def _iter_repo_files() -> list[Path]:
    """Enumerate repository files while honoring .gitignore and .git/info/exclude."""
    if (REPO_ROOT / ".git").exists():
        proc = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            files = []
            for raw in proc.stdout.split(b"\x00"):
                if not raw:
                    continue
                rel = raw.decode("utf-8", errors="replace")
                p = REPO_ROOT / rel
                if p.is_file():
                    files.append(p)
            return files
    return [p for p in REPO_ROOT.rglob("*") if p.is_file()]


def main() -> int:
    errors: list[str] = []

    # 1. Required governance, packaging, and workflow files + authentic GPL-3.0-only LICENSE
    for rel in (
        "LICENSE",
        "CODE_OF_CONDUCT.md",
        "CONTRIBUTING.md",
        "SECURITY.md",
        "README.md",
        "GUIDE.md",
        "ROADMAP.md",
        ".npmignore",
        ".github/workflows/ci.yml",
        ".github/workflows/release.yml",
    ):
        if not (REPO_ROOT / rel).is_file():
            errors.append(f"Missing required file: {rel}")

    npmignore_path = REPO_ROOT / ".npmignore"
    if npmignore_path.is_file():
        npmi = npmignore_path.read_text(encoding="utf-8", errors="replace")
        if "__pycache__" not in npmi or "*.py[cod]" not in npmi:
            errors.append(".npmignore must exclude __pycache__ and *.py[cod]")

    license_path = REPO_ROOT / "LICENSE"
    if license_path.is_file():
        lic = license_path.read_text(encoding="utf-8", errors="replace")
        if "GNU GENERAL PUBLIC LICENSE" not in lic or "Version 3, 29 June 2007" not in lic or "END OF TERMS AND CONDITIONS" not in lic:
            errors.append("LICENSE does not appear to contain the complete GNU GPL v3.0 text")

    # 2. Version consistency across all manifests and entrypoints
    pkg = json.loads((REPO_ROOT / "package.json").read_text(encoding="utf-8"))
    if "!**/__pycache__/**" not in pkg.get("files", []) or "!**/*.pyc" not in pkg.get("files", []):
        errors.append("package.json files array must exclude __pycache__ and *.pyc")
    version = pkg.get("version", "")
    if not version:
        errors.append("package.json missing version")

    init_text = (REPO_ROOT / "src" / "locrag" / "__init__.py").read_text(encoding="utf-8")
    m_init = re.search(r'__version__\s*=\s*"([^"]+)"', init_text)
    if not m_init or m_init.group(1) != version:
        errors.append(f"src/locrag/__init__.py version mismatch (expected {version})")

    pyproj = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    if f'version = "{version}"' not in pyproj:
        errors.append(f"pyproject.toml version mismatch (expected {version})")

    skill_ver = (REPO_ROOT / "skills" / "locrag" / "VERSION").read_text(encoding="utf-8").strip()
    if skill_ver != version:
        errors.append(f"skills/locrag/VERSION ({skill_ver}) != {version}")

    for manifest in (
        ".claude-plugin/plugin.json",
        ".cursor-plugin/plugin.json",
        ".codex-plugin/plugin.json",
    ):
        data = json.loads((REPO_ROOT / manifest).read_text(encoding="utf-8"))
        if data.get("version") != version:
            errors.append(f"{manifest} version ({data.get('version')}) != {version}")
        if data.get("license") != "GPL-3.0-only":
            errors.append(f"{manifest} license ({data.get('license')}) != GPL-3.0-only")

    mkt = json.loads((REPO_ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    if mkt.get("plugins", [{}])[0].get("version") != version:
        errors.append(".claude-plugin/marketplace.json plugin version mismatch")

    srv_path = REPO_ROOT / "server.json"
    if not srv_path.is_file():
        errors.append("Missing required file: server.json")
    else:
        srv = json.loads(srv_path.read_text(encoding="utf-8"))
        srv_name = srv.get("name", "")
        if srv.get("version") != version:
            errors.append(f"server.json version ({srv.get('version')}) != {version}")
        if pkg.get("mcpName") != srv_name:
            errors.append(f"package.json mcpName ({pkg.get('mcpName')}) != server.json name ({srv_name})")
        for idx, pkg_entry in enumerate(srv.get("packages", [])):
            if pkg_entry.get("version") != version:
                errors.append(f"server.json packages[{idx}] version ({pkg_entry.get('version')}) != {version}")
        readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        if f"<!-- mcp-name: {srv_name} -->" not in readme_text:
            errors.append(f"README.md missing PyPI ownership comment <!-- mcp-name: {srv_name} -->")

    # 3. SPDX GPL headers on all source & CLI files
    for py_file in sorted((REPO_ROOT / "src" / "locrag").glob("*.py")):
        head = py_file.read_text(encoding="utf-8", errors="replace")[:300]
        if "SPDX-License-Identifier: GPL-3.0-only" not in head:
            errors.append(f"Missing SPDX GPL-3.0-only header in {py_file.relative_to(REPO_ROOT)}")

    for mjs_file in list((REPO_ROOT / "cli").rglob("*.mjs")) + [REPO_ROOT / ".claude-plugin" / "mcp-launcher.mjs"]:
        head = mjs_file.read_text(encoding="utf-8", errors="replace")[:300]
        if "SPDX-License-Identifier: GPL-3.0-only" not in head:
            errors.append(f"Missing SPDX GPL-3.0-only header in {mjs_file.relative_to(REPO_ROOT)}")

    # 4. Forbidden personal paths or emails anywhere in tracked/non-ignored files
    self_path = Path(__file__).resolve()
    for p in _iter_repo_files():
        if any(part in {".git", ".locrag", ".rag", "__pycache__", "node_modules"} for part in p.parts):
            continue
        if p.resolve() == self_path:
            continue
        if p.suffix.lower() in {".png", ".jpg", ".webp", ".pyc", ".db"}:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for label, rx in FORBIDDEN_PATTERNS:
            if rx.search(text):
                errors.append(f"Forbidden {label} matched in {p.relative_to(REPO_ROOT)}")
        if p.name != "LICENSE" and "\u2014" in text:
            errors.append(f"Em dash (U+2014) found in {p.relative_to(REPO_ROOT)}")

    if errors:
        print("[!] Repository hygiene check failed:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"[OK] Repository hygiene passed (version={version}, license=GPL-3.0-only).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
