// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 bagas39
/**
 * Environment, runtime, provider, and agent detection for the locrag installer.
 */
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export function getHomeDir() {
  const override = (process.env.LOCRAG_HOME || "").trim();
  return override ? path.resolve(override) : os.homedir();
}

export function detectPython() {
  const candidates = process.platform === "win32" ? ["python", "python3", "py"] : ["python3", "python"];
  for (const bin of candidates) {
    const args =
      bin === "py"
        ? ["-3", "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}'); sys.exit(0 if sys.version_info >= (3, 10) else 1)"]
        : ["-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}'); sys.exit(0 if sys.version_info >= (3, 10) else 1)"];
    const res = spawnSync(bin, args, { encoding: "utf8", timeout: 3000 });
    if (res.status === 0) {
      return {
        available: true,
        bin,
        prefixArgs: bin === "py" ? ["-3"] : [],
        version: (res.stdout || "").trim(),
      };
    }
  }
  return { available: false, bin: null, prefixArgs: [], version: "" };
}

export function detectWslDistros() {
  if (process.platform !== "win32") return [];
  try {
    const res = spawnSync("wsl.exe", ["-l", "-q"], { timeout: 3000 });
    if (res.status !== 0 || !res.stdout) return [];
    const buf = res.stdout;
    const text = buf.includes(0) ? buf.toString("utf16le") : buf.toString("utf8");
    return text
      .replace(/^\uFEFF/, "")
      .split(/\r?\n/)
      .map((line) => line.replace(/\0/g, "").trim())
      .filter(Boolean);
  } catch {
    return [];
  }
}

async function fetchJsonWithTimeout(url, timeoutMs = 800) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const resp = await fetch(url, { signal: ctrl.signal });
    if (!resp.ok) return null;
    return await resp.json();
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function probeProviders(
  ollamaUrl = "http://127.0.0.1:11434",
  openaiBaseUrl = "http://127.0.0.1:1234/v1"
) {
  const [ollamaData, openaiData] = await Promise.all([
    fetchJsonWithTimeout(`${ollamaUrl.replace(/\/+$/, "")}/api/tags`),
    fetchJsonWithTimeout(`${openaiBaseUrl.replace(/\/+$/, "")}/models`),
  ]);

  const ollamaModels = Array.isArray(ollamaData?.models)
    ? ollamaData.models.map((m) => m?.name).filter(Boolean)
    : [];
  const openaiModels = Array.isArray(openaiData?.data)
    ? openaiData.data.map((m) => m?.id).filter(Boolean)
    : [];

  return {
    os: process.platform,
    arch: process.arch,
    python: detectPython(),
    ollamaOnline: ollamaData !== null,
    ollamaModels,
    wslDistros: detectWslDistros(),
    openaiCompatOnline: openaiData !== null,
    openaiCompatModels: openaiModels,
  };
}

export function getAgentCatalog(homeDir = getHomeDir(), projectDir = process.cwd()) {
  const geminiGlobal = path.join(homeDir, ".gemini", "config");
  const legacyGemini = path.join(homeDir, ".gemini", "antigravity");
  const agGlobalRoot = fs.existsSync(geminiGlobal) ? geminiGlobal : fs.existsSync(legacyGemini) ? legacyGemini : geminiGlobal;

  return [
    {
      id: "claude",
      label: "Claude Code",
      projectSkillDir: path.join(projectDir, ".claude", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".claude", "skills", "locrag"),
      projectPointerFile: path.join(projectDir, "CLAUDE.md"),
      globalPointerFile: path.join(homeDir, ".claude", "CLAUDE.md"),
      supportsHooks: true,
      detectPaths: [path.join(homeDir, ".claude"), path.join(projectDir, ".claude")],
    },
    {
      id: "antigravity",
      label: "Antigravity",
      projectSkillDir: path.join(projectDir, ".agents", "skills", "locrag"),
      globalSkillDir: path.join(agGlobalRoot, "skills", "locrag"),
      projectRuleFile: path.join(projectDir, ".agents", "rules", "locrag.md"),
      globalRuleFile: path.join(agGlobalRoot, "rules", "locrag.md"),
      supportsHooks: true,
      detectPaths: [agGlobalRoot, path.join(projectDir, ".agents")],
    },
    {
      id: "cursor",
      label: "Cursor",
      projectSkillDir: path.join(projectDir, ".cursor", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".cursor", "skills", "locrag"),
      projectRuleFile: path.join(projectDir, ".cursor", "rules", "locrag.mdc"),
      globalRuleFile: path.join(homeDir, ".cursor", "rules", "locrag.mdc"),
      supportsHooks: false,
      detectPaths: [path.join(homeDir, ".cursor"), path.join(projectDir, ".cursor")],
    },
    {
      id: "codex",
      label: "Codex",
      projectSkillDir: path.join(projectDir, ".agents", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".codex", "skills", "locrag"),
      projectPointerFile: path.join(projectDir, "AGENTS.md"),
      globalPointerFile: path.join(homeDir, ".codex", "AGENTS.md"),
      supportsHooks: false,
      detectPaths: [path.join(homeDir, ".codex"), path.join(projectDir, ".agents")],
    },
    {
      id: "opencode",
      label: "OpenCode",
      projectSkillDir: path.join(projectDir, ".agents", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".config", "opencode", "skills", "locrag"),
      supportsHooks: false,
      detectPaths: [path.join(homeDir, ".config", "opencode")],
    },
    {
      id: "cline",
      label: "Cline",
      projectSkillDir: path.join(projectDir, ".cline", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".cline", "skills", "locrag"),
      supportsHooks: false,
      detectPaths: [path.join(homeDir, ".cline"), path.join(projectDir, ".cline")],
    },
    {
      id: "copilot",
      label: "GitHub Copilot",
      projectSkillDir: path.join(projectDir, ".agents", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".copilot", "skills", "locrag"),
      supportsHooks: false,
      detectPaths: [path.join(homeDir, ".copilot"), path.join(projectDir, ".github")],
    },
    {
      id: "gemini-cli",
      label: "Gemini CLI",
      projectSkillDir: path.join(projectDir, ".agents", "skills", "locrag"),
      globalSkillDir: path.join(homeDir, ".gemini", "skills", "locrag"),
      supportsHooks: false,
      detectPaths: [path.join(homeDir, ".gemini", "skills")],
    },
  ];
}

export function detectPresentAgents(homeDir = getHomeDir(), projectDir = process.cwd()) {
  return getAgentCatalog(homeDir, projectDir).filter((agent) =>
    agent.detectPaths.some((p) => fs.existsSync(p))
  );
}

const PREFERRED_OLLAMA_EMBED_MODELS = [
  "qwen3-embedding:0.6b",
  "qwen3-embedding",
  "embeddinggemma-2",
  "bge-m3",
  "embeddinggemma",
  "nomic-embed-text",
  "mxbai-embed-large",
  "snowflake-arctic-embed",
  "all-minilm",
];

export function pickBestOllamaEmbedModel(models = [], fallback = "qwen3-embedding:0.6b") {
  if (!Array.isArray(models) || models.length === 0) return fallback;
  for (const pref of PREFERRED_OLLAMA_EMBED_MODELS) {
    for (const m of models) {
      const ml = String(m).toLowerCase();
      const base = ml.split(":", 1)[0];
      if (ml === pref || base === pref || ml.startsWith(`${pref}:`)) return m;
    }
  }
  for (const m of models) {
    const ml = String(m).toLowerCase();
    if (ml.includes("embed") || ml.includes("bge") || ml.includes("minilm")) return m;
  }
  return fallback;
}
