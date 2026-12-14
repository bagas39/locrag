#!/usr/bin/env node
// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 bagas39
/**
 * Interactive and scripted CLI installer for locrag.
 */
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline/promises";
import { fileURLToPath } from "node:url";

import {
  detectPresentAgents,
  detectPython,
  getAgentCatalog,
  getHomeDir,
  pickBestOllamaEmbedModel,
  probeProviders,
} from "./lib/detect.mjs";
import {
  installLocrag,
  uninstallLocrag,
  updateInstalledLocrag,
} from "./lib/install.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PACKAGE_ROOT = path.resolve(__dirname, "..");

const PYTHON_SUBCOMMANDS = new Set([
  "bench",
  "scan",
  "index",
  "search",
  "context",
  "dupes",
  "similar",
  "map",
  "find",
  "outline",
  "get",
  "refs",
  "ask",
  "status",
  "stats",
  "setup",
  "mcp",
  "hook",
]);

function forwardToPythonCli(args) {
  const py = detectPython();
  if (!py.available) {
    console.error("[!] Python 3.10+ is required to run `locrag` commands. Install Python 3.10+ and retry.");
    process.exit(1);
  }
  const cliScript = path.join(PACKAGE_ROOT, "skills", "locrag", "scripts", "locrag_cli.py");
  const res = spawnSync(py.bin, [...py.prefixArgs, cliScript, ...args], { stdio: "inherit" });
  process.exit(res.status ?? 1);
}

function readVersion() {
  try {
    const pkg = JSON.parse(fs.readFileSync(path.join(PACKAGE_ROOT, "package.json"), "utf8"));
    return pkg.version || "1.0.0";
  } catch {
    return "1.0.0";
  }
}

function printHelp() {
  console.log(`locrag v${readVersion()}: Local Codebase RAG installer & CLI

Usage:
  npx locrag [installer options]         Run interactive or scripted agent installer
  npx locrag <command> [args...]         Run any locrag CLI command directly

Instant Commands (no separate Python install needed):
  npx locrag bench [--path DIR]            Measure raw reads vs locrag token savings on your repo
  npx locrag scan [--path DIR]             Profile folders, languages, and ignore rules
  npx locrag context "<task>"              1-shot pack: top semantic matches, outlines, and callers
  npx locrag dupes [--threshold 0.85]      Find near-duplicate logic across stored vectors ($0.00)
  npx locrag similar <file.py:symbol>      Find code blocks closest to a target symbol ($0.00)
  npx locrag map [--dir DIR]               1-screen repository symbol map (0-Ollama)
  npx locrag find <symbol>                 Locate global symbol definitions (0-Ollama)
  npx locrag outline <file>                List classes, functions, and line ranges
  npx locrag get <file> --symbols a,b      Fetch one or multiple symbols or a line range
  npx locrag refs <symbol>                 Trace cross-file symbol callers
  npx locrag search "<query>"              Hybrid local RAG or zero-Ollama keyword search
  npx locrag stats                         Show local cumulative token-savings summary
  npx locrag status | index | setup        Manage local 2-layer index and embedding provider

Installer Options:
  --scope <project|global>        Install into current project or user home
  --agents <list>                 Comma-separated: claude,antigravity,cursor,codex,opencode,cline,copilot,gemini-cli,all
  --provider <mode>               ollama | ollama-wsl | openai-compat | none
  --wsl-distro <name>             Windows WSL distro name when using ollama-wsl
  --embed-model <name>            Embedding model name
  --hooks                         Install pre-read / post-write lifecycle hooks (Claude Code & Antigravity)
  --no-hooks                      Skip lifecycle hooks
  --project <dir>                 Target project directory (default: current working directory)
  --update                        Replace existing locrag skill installations
  --uninstall                     Remove installed locrag skills, rules, pointers, and hooks
  --dry-run                       Print planned changes without writing files
  --yes                           Accept detected defaults non-interactively
  -V, --version                   Print version
  -h, --help                      Show this help message`);
}

function parseArgs(argv) {
  const opts = {
    scope: null,
    agents: null,
    provider: null,
    wslDistro: null,
    embedModel: null,
    hooks: null,
    projectDir: process.cwd(),
    update: false,
    uninstall: false,
    dryRun: false,
    yes: false,
    help: false,
    version: false,
  };

  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "-h" || a === "--help") opts.help = true;
    else if (a === "-V" || a === "--version") opts.version = true;
    else if (a === "--update") opts.update = true;
    else if (a === "--uninstall") opts.uninstall = true;
    else if (a === "--dry-run") opts.dryRun = true;
    else if (a === "-y" || a === "--yes") opts.yes = true;
    else if (a === "--hooks") opts.hooks = true;
    else if (a === "--no-hooks") opts.hooks = false;
    else if (a === "--scope" && argv[i + 1]) opts.scope = argv[++i];
    else if (a === "--agents" && argv[i + 1]) opts.agents = argv[++i];
    else if (a === "--provider" && argv[i + 1]) opts.provider = argv[++i];
    else if (a === "--wsl-distro" && argv[i + 1]) opts.wslDistro = argv[++i];
    else if (a === "--embed-model" && argv[i + 1]) opts.embedModel = argv[++i];
    else if (a === "--project" && argv[i + 1]) opts.projectDir = path.resolve(argv[++i]);
    else {
      console.error(`[!] Unknown or incomplete option: ${a}`);
      process.exit(1);
    }
  }
  return opts;
}

function resolveAgentsByFlag(flag, catalog, detected) {
  if (!flag) return detected.length > 0 ? detected : catalog.slice(0, 4);
  const parts = flag.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
  if (parts.includes("all")) return catalog;
  const byId = new Map(catalog.map((a) => [a.id, a]));
  const picked = [];
  for (const p of parts) {
    const match = byId.get(p);
    if (!match) {
      console.error(`[!] Unknown agent '${p}'. Valid: ${catalog.map((a) => a.id).join(", ")}`);
      process.exit(1);
    }
    picked.push(match);
  }
  return picked;
}

async function runInteractive(opts, homeDir, catalog, probe) {
  const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
  try {
    console.log(`\nlocrag v${readVersion()} installer\n`);
    console.log(`OS       : ${probe.os} (${probe.arch})`);
    console.log(
      `Python   : ${probe.python.available ? `${probe.python.version} (${probe.python.bin})` : "NOT FOUND (Python 3.10+ required to run locrag)"}`
    );
    console.log(
      `Ollama   : ${probe.ollamaOnline ? `ONLINE (${probe.ollamaModels.slice(0, 4).join(", ") || "ready"})` : "not running"}`
    );
    if (process.platform === "win32") {
      console.log(`WSL      : ${probe.wslDistros.length ? probe.wslDistros.join(", ") : "none detected"}`);
    }
    console.log(
      `LM Studio: ${probe.openaiCompatOnline ? `ONLINE (${probe.openaiCompatModels.slice(0, 3).join(", ") || "ready"})` : "not running at 127.0.0.1:1234"}`
    );

    const scopeAns = opts.scope || (await rl.question("\nInstall scope? [1] Project (.agents/.claude)  [2] Global (~/.claude, ~/.gemini) (default 1): ")).trim();
    const scope = scopeAns === "2" || scopeAns === "global" ? "global" : "project";

    const detected = detectPresentAgents(homeDir, opts.projectDir);
    const defaultAgentIds = (detected.length > 0 ? detected : catalog.slice(0, 4)).map((a) => a.id).join(",");
    console.log("\nAvailable agents:");
    catalog.forEach((a, idx) => console.log(`  [${idx + 1}] ${a.id.padEnd(12)} (${a.label})`));
    const agentAns =
      opts.agents ||
      (await rl.question(`Select agents by comma-separated IDs or 'all' [${defaultAgentIds}]: `)).trim() ||
      defaultAgentIds;
    const selectedAgents = resolveAgentsByFlag(agentAns, catalog, detected);

    let provider = opts.provider;
    let wslDistro = opts.wslDistro || "";
    let embedModel = opts.embedModel || "";

    if (!provider) {
      console.log("\nEmbedding provider:");
      console.log("  [1] Native Ollama (macOS / Linux / Windows, 0 cloud tokens)");
      if (process.platform === "win32") {
        console.log("  [2] Ollama via Windows WSL");
        console.log("  [3] OpenAI-compatible server (LM Studio / llama.cpp / vLLM)");
        console.log("  [4] Zero-Ollama / Low-RAM mode (keyword + symbol tools only)");
      } else {
        console.log("  [2] OpenAI-compatible server (LM Studio / llama.cpp / vLLM)");
        console.log("  [3] Zero-Ollama / Low-RAM mode (keyword + symbol tools only)");
      }
      const defChoice = probe.ollamaOnline ? "1" : probe.openaiCompatOnline ? (process.platform === "win32" ? "3" : "2") : (process.platform === "win32" ? "4" : "3");
      const pAns = (await rl.question(`Choice [${defChoice}]: `)).trim() || defChoice;
      if (process.platform === "win32") {
        provider = pAns === "2" ? "ollama-wsl" : pAns === "3" ? "openai-compat" : pAns === "4" ? "none" : "ollama";
      } else {
        provider = pAns === "2" ? "openai-compat" : pAns === "3" ? "none" : "ollama";
      }
    }

    if (provider === "ollama-wsl" && !wslDistro) {
      const defDistro = probe.wslDistros[0] || "";
      wslDistro = (await rl.question(`WSL distro name [${defDistro || "default"}]: `)).trim() || defDistro;
    }

    let enableHooks = opts.hooks;
    if (enableHooks === null && selectedAgents.some((a) => a.supportsHooks)) {
      const hAns = (await rl.question("Enable pre-read (>150 line guard) & post-write auto-sync hooks? [y/N]: ")).trim().toLowerCase();
      enableHooks = hAns === "y" || hAns === "yes";
    }

    const detectedEmbed = pickBestOllamaEmbedModel(probe.ollamaModels);
    return {
      scope,
      selectedAgents,
      providerConfig: {
        provider,
        wslDistro,
        embedModel: provider === "openai-compat" ? undefined : embedModel || detectedEmbed,
        openaiEmbedModel: provider === "openai-compat" ? embedModel || undefined : undefined,
      },
      enableHooks: Boolean(enableHooks),
    };
  } finally {
    rl.close();
  }
}

async function main() {
  const rawArgs = process.argv.slice(2);
  if (rawArgs.length > 0 && PYTHON_SUBCOMMANDS.has(rawArgs[0])) {
    forwardToPythonCli(rawArgs);
    return;
  }
  const installerArgs = rawArgs[0] === "install" ? rawArgs.slice(1) : rawArgs;
  const opts = parseArgs(installerArgs);
  if (opts.help) {
    printHelp();
    return;
  }
  if (opts.version) {
    console.log(`locrag ${readVersion()}`);
    return;
  }

  const homeDir = getHomeDir();
  const catalog = getAgentCatalog(homeDir, opts.projectDir);

  if (opts.update) {
    const updated = updateInstalledLocrag({
      packageRoot: PACKAGE_ROOT,
      homeDir,
      projectDir: opts.projectDir,
      catalog,
      dryRun: opts.dryRun,
    });
    if (updated.length === 0) {
      console.log("No existing locrag skill directories found to update.");
    } else {
      console.log(opts.dryRun ? "[dry-run] Would update:" : "Updated locrag installations:");
      updated.forEach((u) => console.log(`  - ${u}`));
    }
    return;
  }

  if (opts.uninstall) {
    const removed = uninstallLocrag({
      homeDir,
      projectDir: opts.projectDir,
      catalog,
      dryRun: opts.dryRun,
    });
    if (removed.length === 0) {
      console.log("No locrag artifacts found to remove.");
    } else {
      console.log(opts.dryRun ? "[dry-run] Would remove:" : "Removed locrag artifacts:");
      removed.forEach((r) => console.log(`  - ${r}`));
    }
    return;
  }

  const probe = await probeProviders();
  let plan;

  if (opts.yes || !process.stdin.isTTY || (opts.scope && opts.agents && opts.provider)) {
    const detected = detectPresentAgents(homeDir, opts.projectDir);
    const scope = opts.scope === "global" ? "global" : "project";
    const selectedAgents = resolveAgentsByFlag(opts.agents, catalog, detected);
    const defaultProvider = probe.ollamaOnline ? "ollama" : probe.openaiCompatOnline ? "openai-compat" : "none";
    const provider = opts.provider || defaultProvider;
    const detectedEmbed = pickBestOllamaEmbedModel(probe.ollamaModels);
    plan = {
      scope,
      selectedAgents,
      providerConfig: {
        provider,
        wslDistro: opts.wslDistro || (provider === "ollama-wsl" ? probe.wslDistros[0] || "" : ""),
        embedModel: provider === "openai-compat" ? undefined : opts.embedModel || detectedEmbed,
        openaiEmbedModel: provider === "openai-compat" ? opts.embedModel || undefined : undefined,
      },
      enableHooks: Boolean(opts.hooks),
    };
  } else {
    plan = await runInteractive(opts, homeDir, catalog, probe);
  }

  const actions = installLocrag({
    packageRoot: PACKAGE_ROOT,
    homeDir,
    projectDir: opts.projectDir,
    scope: plan.scope,
    agents: plan.selectedAgents,
    providerConfig: plan.providerConfig,
    enableHooks: plan.enableHooks,
    pythonBin: probe.python.bin,
    dryRun: opts.dryRun,
  });

  console.log(opts.dryRun ? "\n[dry-run] Planned actions:" : "\nInstalled locrag:");
  actions.forEach((a) => console.log(`  - ${a}`));
  if (!probe.python.available) {
    console.log("\n[!] Warning: Python 3.10+ was not detected on PATH. Install Python 3.10+ before running locrag.");
  }
  console.log("\nNext steps inside any repository:");
  console.log("  1. Benchmark savings right away : npx locrag bench");
  console.log("  2. Profile your repository      : npx locrag scan");
  console.log("  3. Build local index            : npx locrag index (or --keyword-only on low-RAM machines)");
}

main().catch((err) => {
  console.error(`[!] Installer error: ${err?.message || err}`);
  process.exit(1);
});
