#!/usr/bin/env node
// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 bagas39
/**
 * Starts locrag_mcp.py with a working Python 3 executable on the current OS.
 */
import { spawn, spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const server = path.join(here, "..", "skills", "locrag", "scripts", "locrag_mcp.py");

const candidates = process.platform === "win32" ? ["python", "python3", "py"] : ["python3", "python"];

// Probe `-c "import sys"` so the Windows Store stub or broken pyenv shims are skipped.
const python = candidates.find((bin) => {
  const args = bin === "py" ? ["-3", "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"] : ["-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"];
  return spawnSync(bin, args, { stdio: "ignore" }).status === 0;
});

if (!python) {
  console.error(
    `locrag-mcp: no Python 3.10+ found (tried ${candidates.join(", ")}). Install Python 3.10+ to run the MCP server.`
  );
  process.exit(1);
}

const spawnArgs = python === "py" ? ["-3", server] : [server];
const child = spawn(python, spawnArgs, { stdio: "inherit" });
child.on("exit", (code, signal) => process.exit(signal ? 1 : (code ?? 0)));
