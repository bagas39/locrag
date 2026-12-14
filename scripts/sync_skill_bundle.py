#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Sync `src/locrag/*.py` into the self-contained skill bundle `skills/locrag/scripts/locrag/`."""

import argparse
from pathlib import Path
import shutil
import sys


def sync_bundle(repo_root: Path, check_only: bool = False) -> int:
    src_dir = repo_root / "src" / "locrag"
    dst_dir = repo_root / "skills" / "locrag" / "scripts" / "locrag"

    if not src_dir.is_dir():
        print(f"[!] Missing source directory: {src_dir}", file=sys.stderr)
        return 1

    src_files = {p.name: p for p in sorted(src_dir.glob("*.py"))}
    dst_files = {p.name: p for p in sorted(dst_dir.glob("*.py"))} if dst_dir.is_dir() else {}

    mismatches: list[str] = []
    for name, src_path in src_files.items():
        dst_path = dst_dir / name
        if not dst_path.is_file():
            mismatches.append(f"missing: {name}")
            continue
        if src_path.read_bytes() != dst_path.read_bytes():
            mismatches.append(f"outdated: {name}")

    for extra_name in sorted(set(dst_files.keys()) - set(src_files.keys())):
        mismatches.append(f"extra: {extra_name}")

    if check_only:
        if mismatches:
            print("[!] Skill bundle is out of sync with src/locrag:", file=sys.stderr)
            for item in mismatches:
                print(f"  - {item}", file=sys.stderr)
            print("Run: python scripts/sync_skill_bundle.py", file=sys.stderr)
            return 1
        print(f"[OK] Skill bundle matches src/locrag ({len(src_files)} files).")
        return 0

    dst_dir.mkdir(parents=True, exist_ok=True)
    for extra_name in set(dst_files.keys()) - set(src_files.keys()):
        dst_files[extra_name].unlink()

    for name, src_path in src_files.items():
        shutil.copy2(src_path, dst_dir / name)

    print(f"[OK] Synced {len(src_files)} modules into {dst_dir}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Sync src/locrag into skills/locrag/scripts/locrag.")
    parser.add_argument("--check", action="store_true", help="Verify sync without modifying files")
    args = parser.parse_args()
    repo_root = Path(__file__).resolve().parent.parent
    sys.exit(sync_bundle(repo_root, check_only=args.check))


if __name__ == "__main__":
    main()
