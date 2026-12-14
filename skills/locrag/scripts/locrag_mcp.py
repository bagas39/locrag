#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Standalone skill-bundle stdio MCP server launcher for locrag."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from locrag.mcp_server import main

if __name__ == "__main__":
    main()
