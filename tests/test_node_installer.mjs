// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 bagas39
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..");
const CLI_ENTRY = path.join(REPO_ROOT, "cli", "index.mjs");

function runCli(args, envExtra = {}) {
  return spawnSync("node", [CLI_ENTRY, ...args], {
    encoding: "utf8",
    env: { ...process.env, ...envExtra },
  });
}

test("cli --help, --version, and --dry-run", () => {
  const help = runCli(["--help"]);
  assert.equal(help.status, 0);
  assert.match(help.stdout, /Local Codebase RAG installer & CLI/);
  assert.match(help.stdout, /npx locrag bench/);

  const pkg = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, "package.json"), "utf8"));
  const ver = runCli(["--version"]);
  assert.equal(ver.status, 0);
  assert.equal(ver.stdout.trim(), `locrag ${pkg.version}`);

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "locrag-dry-"));
  try {
    const homeDir = path.join(tmp, "home");
    const projDir = path.join(tmp, "proj");
    fs.mkdirSync(homeDir, { recursive: true });
    fs.mkdirSync(projDir, { recursive: true });

    const dry = runCli(
      ["--yes", "--dry-run", "--scope", "project", "--agents", "claude,antigravity", "--provider", "none", "--hooks", "--project", projDir],
      { LOCRAG_HOME: homeDir }
    );
    assert.equal(dry.status, 0, dry.stderr);
    assert.match(dry.stdout, /\[dry-run\] Planned actions/);
    assert.equal(fs.existsSync(path.join(projDir, ".claude", "skills", "locrag")), false);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("node cli forwards bench, scan, and stats directly to bundled Python CLI", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "locrag-fwd-"));
  try {
    const statsFile = path.join(tmp, "stats.json");
    const projDir = path.join(tmp, "repo");
    fs.mkdirSync(path.join(projDir, "src"), { recursive: true });
    fs.writeFileSync(
      path.join(projDir, "src", "service.py"),
      Array.from({ length: 20 }, (_, i) => `def fn_${i}():\n    return ${i}`).join("\n") + "\n",
      "utf8"
    );

    const bench = runCli(["bench", "--path", projDir], { LOCRAG_NO_STATS: "1" });
    assert.equal(bench.status, 0, bench.stderr);
    assert.match(bench.stdout, /Total across workflow/);

    const scan = runCli(["scan", "--path", projDir], { LOCRAG_STATS_PATH: statsFile });
    assert.equal(scan.status, 0, scan.stderr);
    assert.match(scan.stdout, /1 active text files/);

    const stats = runCli(["stats"], { LOCRAG_STATS_PATH: statsFile });
    assert.equal(stats.status, 0, stats.stderr);
    assert.match(stats.stdout, /locrag stats \(local savings\)/);

    const mapRes = runCli(["map", "--path", projDir], { LOCRAG_NO_STATS: "1" });
    assert.equal(mapRes.status, 0, mapRes.stderr);
    assert.match(mapRes.stdout, /fn_0/);

    const findRes = runCli(["find", "fn_0", "--path", projDir], { LOCRAG_NO_STATS: "1" });
    assert.equal(findRes.status, 0, findRes.stderr);
    assert.match(findRes.stdout, /service\.py/);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("install, idempotent pointer patching, hooks, update, and uninstall", () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "locrag-inst-"));
  try {
    const homeDir = path.join(tmp, "home");
    const projDir = path.join(tmp, "proj");
    fs.mkdirSync(homeDir, { recursive: true });
    fs.mkdirSync(projDir, { recursive: true });

    const claudeMd = path.join(projDir, "CLAUDE.md");
    const agentsMd = path.join(projDir, "AGENTS.md");
    fs.writeFileSync(claudeMd, "# Existing Team Rules\nKeep tests passing.\n", "utf8");
    fs.writeFileSync(agentsMd, "# Project Agents\n", "utf8");

    const inst = runCli(
      [
        "--yes",
        "--scope",
        "project",
        "--agents",
        "claude,antigravity,codex,cursor",
        "--provider",
        "none",
        "--hooks",
        "--project",
        projDir,
      ],
      { LOCRAG_HOME: homeDir }
    );
    assert.equal(inst.status, 0, inst.stderr);

    assert.equal(fs.existsSync(path.join(projDir, ".claude", "skills", "locrag", "SKILL.md")), true);
    assert.equal(fs.existsSync(path.join(projDir, ".agents", "skills", "locrag", "SKILL.md")), true);
    assert.equal(fs.existsSync(path.join(projDir, ".cursor", "skills", "locrag", "SKILL.md")), true);
    assert.equal(fs.existsSync(path.join(projDir, ".cursor", "rules", "locrag.mdc")), true);
    assert.equal(fs.existsSync(path.join(homeDir, ".locrag", "config.json")), true);

    const cfg = JSON.parse(fs.readFileSync(path.join(homeDir, ".locrag", "config.json"), "utf8"));
    assert.equal(cfg.provider, "none");

    const claudeHooks = JSON.parse(fs.readFileSync(path.join(projDir, ".claude", "settings.json"), "utf8"));
    assert.equal(Array.isArray(claudeHooks.hooks.PreToolUse), true);
    assert.equal(Array.isArray(claudeHooks.hooks.PostToolUse), true);

    const agHooks = JSON.parse(fs.readFileSync(path.join(projDir, ".gemini", "hooks.json"), "utf8"));
    assert.equal(Array.isArray(agHooks.hooks.pre_read_file), true);
    assert.equal(Array.isArray(agHooks.hooks.post_write_code), true);

    // Verify existing content preserved and markers added once
    const updatedClaudeMd = fs.readFileSync(claudeMd, "utf8");
    assert.match(updatedClaudeMd, /Existing Team Rules/);
    assert.match(updatedClaudeMd, /<!-- locrag:start -->/);

    // Re-running install must remain idempotent (only 1 start marker)
    const inst2 = runCli(
      ["--yes", "--scope", "project", "--agents", "claude,codex", "--provider", "none", "--hooks", "--project", projDir],
      { LOCRAG_HOME: homeDir }
    );
    assert.equal(inst2.status, 0, inst2.stderr);
    const claudeMdTwice = fs.readFileSync(claudeMd, "utf8");
    assert.equal(claudeMdTwice.match(/<!-- locrag:start -->/g)?.length, 1);

    // Update command
    const upd = runCli(["--update", "--project", projDir], { LOCRAG_HOME: homeDir });
    assert.equal(upd.status, 0, upd.stderr);
    assert.match(upd.stdout, /Updated locrag installations/);

    // Uninstall command cleans skills, pointers (preserving original text), rules, and hooks
    const uninst = runCli(["--uninstall", "--project", projDir], { LOCRAG_HOME: homeDir });
    assert.equal(uninst.status, 0, uninst.stderr);
    assert.equal(fs.existsSync(path.join(projDir, ".claude", "skills", "locrag")), false);
    assert.equal(fs.existsSync(path.join(projDir, ".agents", "skills", "locrag")), false);
    assert.equal(fs.existsSync(path.join(projDir, ".cursor", "rules", "locrag.mdc")), false);

    const finalClaudeMd = fs.readFileSync(claudeMd, "utf8");
    assert.match(finalClaudeMd, /Existing Team Rules/);
    assert.doesNotMatch(finalClaudeMd, /locrag:start/);

    const finalClaudeSettings = JSON.parse(fs.readFileSync(path.join(projDir, ".claude", "settings.json"), "utf8"));
    assert.equal(finalClaudeSettings.hooks.PreToolUse, undefined);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});
