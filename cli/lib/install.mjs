// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 bagas39
/**
 * Idempotent skill, rule, pointer, provider config, and hook installer for locrag.
 */
import fs from "node:fs";
import path from "node:path";

const START_MARKER = "<!-- locrag:start -->";
const END_MARKER = "<!-- locrag:end -->";

function copyTree(srcDir, dstDir) {
  fs.mkdirSync(dstDir, { recursive: true });
  for (const entry of fs.readdirSync(srcDir, { withFileTypes: true })) {
    if (entry.name === "__pycache__" || entry.name.endsWith(".pyc")) continue;
    const srcPath = path.join(srcDir, entry.name);
    const dstPath = path.join(dstDir, entry.name);
    if (entry.isDirectory()) {
      copyTree(srcPath, dstPath);
    } else if (entry.isFile()) {
      fs.copyFileSync(srcPath, dstPath);
    }
  }
}

export function patchPointerFile(filePath, pointerBody, dryRun = false) {
  const block = `${START_MARKER}\n${pointerBody.trim()}\n${END_MARKER}`;
  const exists = fs.existsSync(filePath);
  const current = exists ? fs.readFileSync(filePath, "utf8") : "";
  const rx = new RegExp(`${START_MARKER}[\\s\\S]*?${END_MARKER}`, "m");

  let next;
  if (rx.test(current)) {
    next = current.replace(rx, block);
  } else if (current.trim().length > 0) {
    next = `${current.replace(/\s+$/, "")}\n\n${block}\n`;
  } else {
    next = `${block}\n`;
  }

  if (next === current) return false;
  if (!dryRun) {
    fs.mkdirSync(path.dirname(filePath), { recursive: true });
    fs.writeFileSync(filePath, next, "utf8");
  }
  return true;
}

export function removePointerBlock(filePath, dryRun = false) {
  if (!fs.existsSync(filePath)) return false;
  const current = fs.readFileSync(filePath, "utf8");
  const rx = new RegExp(`\\n?${START_MARKER}[\\s\\S]*?${END_MARKER}\\n?`, "m");
  if (!rx.test(current)) return false;
  const cleaned = current.replace(rx, "\n").trim();
  if (!dryRun) {
    if (cleaned.length === 0) {
      fs.unlinkSync(filePath);
    } else {
      fs.writeFileSync(filePath, `${cleaned}\n`, "utf8");
    }
  }
  return true;
}

function readJsonSafe(filePath) {
  if (!fs.existsSync(filePath)) return {};
  try {
    const parsed = JSON.parse(fs.readFileSync(filePath, "utf8"));
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return null;
  }
}

function writeJsonSafe(filePath, obj, dryRun = false) {
  if (dryRun) return;
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, `${JSON.stringify(obj, null, 2)}\n`, "utf8");
}

function installClaudeHooks(settingsPath, hookScriptPath, pythonBin, dryRun = false) {
  const data = readJsonSafe(settingsPath);
  if (data === null) {
    return { updated: false, skippedReason: `malformed JSON at ${settingsPath}` };
  }
  const pyCmd = pythonBin === "py" ? "py -3" : pythonBin || (process.platform === "win32" ? "python" : "python3");
  const preCmd = `${pyCmd} "${hookScriptPath}" pre-read`;
  const postCmd = `${pyCmd} "${hookScriptPath}" post-write`;

  data.hooks = data.hooks && typeof data.hooks === "object" ? data.hooks : {};
  const ensureHookEntry = (eventName, matcher, command) => {
    const arr = Array.isArray(data.hooks[eventName]) ? data.hooks[eventName] : [];
    const already = arr.some(
      (entry) =>
        entry &&
        entry.matcher === matcher &&
        Array.isArray(entry.hooks) &&
        entry.hooks.some((h) => typeof h?.command === "string" && h.command.includes("locrag_hook.py"))
    );
    if (!already) {
      arr.push({
        matcher,
        hooks: [{ type: "command", command }],
      });
    }
    data.hooks[eventName] = arr;
  };

  ensureHookEntry("PreToolUse", "Read", preCmd);
  ensureHookEntry("PostToolUse", "Write|Edit", postCmd);
  writeJsonSafe(settingsPath, data, dryRun);
  return { updated: true };
}

function removeClaudeHooks(settingsPath, dryRun = false) {
  const data = readJsonSafe(settingsPath);
  if (!data || !data.hooks || typeof data.hooks !== "object") return false;
  let changed = false;
  for (const eventName of ["PreToolUse", "PostToolUse"]) {
    if (!Array.isArray(data.hooks[eventName])) continue;
    const filtered = data.hooks[eventName].filter(
      (entry) =>
        !(
          entry &&
          Array.isArray(entry.hooks) &&
          entry.hooks.some((h) => typeof h?.command === "string" && h.command.includes("locrag_hook.py"))
        )
    );
    if (filtered.length !== data.hooks[eventName].length) {
      changed = true;
      if (filtered.length === 0) delete data.hooks[eventName];
      else data.hooks[eventName] = filtered;
    }
  }
  if (changed) writeJsonSafe(settingsPath, data, dryRun);
  return changed;
}

function installAntigravityHooks(hooksPath, hookScriptPath, pythonBin, dryRun = false) {
  const data = readJsonSafe(hooksPath);
  if (data === null) {
    return { updated: false, skippedReason: `malformed JSON at ${hooksPath}` };
  }
  const pyCmd = pythonBin === "py" ? "py -3" : pythonBin || (process.platform === "win32" ? "python" : "python3");
  data.hooks = data.hooks && typeof data.hooks === "object" ? data.hooks : {};

  const upsert = (eventName, subcommand) => {
    const arr = Array.isArray(data.hooks[eventName]) ? data.hooks[eventName] : [];
    const exists = arr.some(
      (h) => typeof h?.command === "string" && h.command.includes("locrag_hook.py")
    );
    if (!exists) {
      arr.push({
        command: `${pyCmd} "${hookScriptPath}" ${subcommand}`,
        show_output: false,
      });
    }
    data.hooks[eventName] = arr;
  };

  upsert("pre_read_file", "pre-read");
  upsert("post_write_code", "post-write");
  writeJsonSafe(hooksPath, data, dryRun);
  return { updated: true };
}

function removeAntigravityHooks(hooksPath, dryRun = false) {
  const data = readJsonSafe(hooksPath);
  if (!data || !data.hooks || typeof data.hooks !== "object") return false;
  let changed = false;
  for (const eventName of ["pre_read_file", "post_write_code"]) {
    if (!Array.isArray(data.hooks[eventName])) continue;
    const filtered = data.hooks[eventName].filter(
      (h) => !(typeof h?.command === "string" && h.command.includes("locrag_hook.py"))
    );
    if (filtered.length !== data.hooks[eventName].length) {
      changed = true;
      if (filtered.length === 0) delete data.hooks[eventName];
      else data.hooks[eventName] = filtered;
    }
  }
  if (changed) writeJsonSafe(hooksPath, data, dryRun);
  return changed;
}

export function writeGlobalProviderConfig(homeDir, providerConfig, dryRun = false) {
  const cfgPath = path.join(homeDir, ".locrag", "config.json");
  const existing = readJsonSafe(cfgPath) || {};
  const merged = {
    provider: providerConfig.provider || existing.provider || "ollama",
    ollama_url: providerConfig.ollamaUrl || existing.ollama_url || "http://127.0.0.1:11434",
    wsl_distro: providerConfig.wslDistro ?? existing.wsl_distro ?? "",
    embed_model: providerConfig.embedModel || existing.embed_model || "qwen3-embedding:0.6b",
    llm_model: existing.llm_model || "",
    openai_base_url: providerConfig.openaiBaseUrl || existing.openai_base_url || "http://127.0.0.1:1234/v1",
    openai_api_key_env: existing.openai_api_key_env || "OPENAI_API_KEY",
    openai_embed_model: providerConfig.openaiEmbedModel || existing.openai_embed_model || "text-embedding-nomic-embed-text-v1.5",
  };
  writeJsonSafe(cfgPath, merged, dryRun);
  return cfgPath;
}

export function installLocrag({
  packageRoot,
  homeDir,
  projectDir,
  scope,
  agents,
  providerConfig,
  enableHooks,
  pythonBin,
  dryRun = false,
}) {
  const skillSrc = path.join(packageRoot, "skills", "locrag");
  const ruleMdSrc = path.join(packageRoot, "rules", "locrag.md");
  const ruleMdcSrc = path.join(packageRoot, "rules", "locrag.mdc");
  const ruleMdText = fs.readFileSync(ruleMdSrc, "utf8");
  const ruleMdcText = fs.readFileSync(ruleMdcSrc, "utf8");

  const actions = [];
  const copiedSkillDirs = new Set();
  const touchedRules = new Set();

  for (const agent of agents) {
    const skillDest = scope === "global" ? agent.globalSkillDir : agent.projectSkillDir;
    if (!copiedSkillDirs.has(skillDest)) {
      copiedSkillDirs.add(skillDest);
      const actionType = fs.existsSync(skillDest) ? "updated skill" : "installed skill";
      if (!dryRun) {
        fs.rmSync(skillDest, { recursive: true, force: true });
        copyTree(skillSrc, skillDest);
      }
      actions.push(`${actionType}: ${skillDest}`);
    }

    const pointerFile = scope === "global" ? agent.globalPointerFile : agent.projectPointerFile;
    if (pointerFile && !touchedRules.has(pointerFile)) {
      touchedRules.add(pointerFile);
      if (patchPointerFile(pointerFile, ruleMdText, dryRun)) {
        actions.push(`updated pointer: ${pointerFile}`);
      }
    }

    const ruleFile = scope === "global" ? agent.globalRuleFile : agent.projectRuleFile;
    if (ruleFile && !touchedRules.has(ruleFile)) {
      touchedRules.add(ruleFile);
      const body = ruleFile.endsWith(".mdc") ? ruleMdcText : ruleMdText;
      if (!dryRun) {
        fs.mkdirSync(path.dirname(ruleFile), { recursive: true });
        fs.writeFileSync(ruleFile, body, "utf8");
      }
      actions.push(`wrote rule: ${ruleFile}`);
    }

    if (enableHooks && agent.supportsHooks) {
      const hookScript = path.join(skillDest, "scripts", "locrag_hook.py");
      if (agent.id === "claude") {
        const settingsPath =
          scope === "global"
            ? path.join(homeDir, ".claude", "settings.json")
            : path.join(projectDir, ".claude", "settings.json");
        const res = installClaudeHooks(settingsPath, hookScript, pythonBin, dryRun);
        actions.push(
          res.updated
            ? `configured Claude Code hooks: ${settingsPath}`
            : `skipped Claude Code hooks (${res.skippedReason})`
        );
      } else if (agent.id === "antigravity") {
        const hooksPath =
          scope === "global"
            ? path.join(path.dirname(path.dirname(agent.globalSkillDir)), "hooks.json")
            : path.join(projectDir, ".gemini", "hooks.json");
        const res = installAntigravityHooks(hooksPath, hookScript, pythonBin, dryRun);
        actions.push(
          res.updated
            ? `configured Antigravity hooks: ${hooksPath}`
            : `skipped Antigravity hooks (${res.skippedReason})`
        );
      }
    }
  }

  if (providerConfig) {
    const cfgPath = writeGlobalProviderConfig(homeDir, providerConfig, dryRun);
    actions.push(`saved provider config (${providerConfig.provider}): ${cfgPath}`);
  }

  return actions;
}

export function updateInstalledLocrag({ packageRoot, homeDir, projectDir, catalog, dryRun = false }) {
  const skillSrc = path.join(packageRoot, "skills", "locrag");
  const newVer = fs.readFileSync(path.join(skillSrc, "VERSION"), "utf8").trim();
  const seen = new Set();
  const updated = [];

  for (const agent of catalog) {
    for (const dir of [agent.projectSkillDir, agent.globalSkillDir]) {
      if (seen.has(dir) || !fs.existsSync(dir)) continue;
      seen.add(dir);
      const verFile = path.join(dir, "VERSION");
      const oldVer = fs.existsSync(verFile) ? fs.readFileSync(verFile, "utf8").trim() : "unknown";
      if (!dryRun) {
        fs.rmSync(dir, { recursive: true, force: true });
        copyTree(skillSrc, dir);
      }
      updated.push(`${dir} (${oldVer} -> ${newVer})`);
    }
  }
  return updated;
}

export function uninstallLocrag({ homeDir, projectDir, catalog, dryRun = false }) {
  const removed = [];
  const seen = new Set();

  for (const agent of catalog) {
    for (const dir of [agent.projectSkillDir, agent.globalSkillDir]) {
      if (seen.has(dir) || !fs.existsSync(dir)) continue;
      seen.add(dir);
      if (!dryRun) fs.rmSync(dir, { recursive: true, force: true });
      removed.push(`removed skill: ${dir}`);
    }
    for (const pf of [agent.projectPointerFile, agent.globalPointerFile]) {
      if (pf && removePointerBlock(pf, dryRun)) {
        removed.push(`cleaned pointer: ${pf}`);
      }
    }
    for (const rf of [agent.projectRuleFile, agent.globalRuleFile]) {
      if (rf && fs.existsSync(rf)) {
        if (!dryRun) fs.unlinkSync(rf);
        removed.push(`removed rule: ${rf}`);
      }
    }
  }

  for (const claudeSettings of [
    path.join(projectDir, ".claude", "settings.json"),
    path.join(homeDir, ".claude", "settings.json"),
  ]) {
    if (removeClaudeHooks(claudeSettings, dryRun)) {
      removed.push(`removed Claude Code hooks: ${claudeSettings}`);
    }
  }

  for (const agHooks of [
    path.join(projectDir, ".gemini", "hooks.json"),
    path.join(homeDir, ".gemini", "config", "hooks.json"),
    path.join(homeDir, ".gemini", "antigravity", "hooks.json"),
  ]) {
    if (removeAntigravityHooks(agHooks, dryRun)) {
      removed.push(`removed Antigravity hooks: ${agHooks}`);
    }
  }

  return removed;
}
