#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Wrapper entry point running the locrag token-saving benchmark."""

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from locrag.benchmark import format_markdown, run_benchmark  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="Measure raw file reads vs locrag token footprint.")
    parser.add_argument("--path", default=str(REPO_ROOT), help="Repository path to benchmark (default: locrag repo)")
    args = parser.parse_args()
    report = run_benchmark(Path(args.path))
    print(format_markdown(report))


if __name__ == "__main__":
    main()
