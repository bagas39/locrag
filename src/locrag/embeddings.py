# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Cross-platform embedding and local LLM client (Ollama, Windows WSL, OpenAI-compat, None)."""

import atexit
import json
import os
import platform
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import GlobalConfig
from .constants import DEFAULT_OLLAMA_EMBED_MODEL, MAX_CHUNK_CHARS, PREFERRED_OLLAMA_EMBED_MODELS
from .vectors import has_numpy

_wsl_keepalive_proc: subprocess.Popen | None = None
_last_provider_check: dict[str, float] = {}


def _cleanup_wsl_keepalive():
    global _wsl_keepalive_proc
    if _wsl_keepalive_proc is not None:
        try:
            if _wsl_keepalive_proc.poll() is None:
                _wsl_keepalive_proc.terminate()
                try:
                    _wsl_keepalive_proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    _wsl_keepalive_proc.kill()
        except Exception:
            pass
        _wsl_keepalive_proc = None


atexit.register(_cleanup_wsl_keepalive)


def detect_wsl_distros() -> list[str]:
    """List installed Windows Subsystem for Linux distributions cleanly (UTF-16LE safe)."""
    if os.name != "nt":
        return []
    try:
        proc = subprocess.run(
            ["wsl.exe", "-l", "-q"],
            capture_output=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout:
            return []
        raw = proc.stdout
        if b"\x00" in raw:
            text = raw.decode("utf-16-le", errors="replace")
        else:
            text = raw.decode("utf-8", errors="replace")
        distros = []
        for line in text.lstrip("\ufeff").splitlines():
            clean = line.replace("\x00", "").strip()
            if clean:
                distros.append(clean)
        return distros
    except Exception:
        return []


def _spawn_wsl_keepalive(distro: str = "") -> bool:
    global _wsl_keepalive_proc
    if os.name != "nt":
        return False
    if _wsl_keepalive_proc is not None and _wsl_keepalive_proc.poll() is None:
        return True

    cmd = ["wsl.exe"]
    if distro:
        cmd.extend(["-d", distro])
    cmd.extend(["--", "sleep", "300"])

    popen_kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "creationflags": (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        ),
    }
    try:
        _wsl_keepalive_proc = subprocess.Popen(cmd, **popen_kwargs)
        return True
    except Exception:
        _wsl_keepalive_proc = None
        return False


def _ping_ollama_url(url: str, timeout: float = 0.8) -> list[str] | None:
    try:
        req = urllib.request.Request(f"{url.rstrip('/')}/api/tags")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return [m["name"] for m in data.get("models", []) if isinstance(m, dict) and "name" in m]
    except Exception:
        return None
    return None


def _ping_openai_url(base_url: str, api_key_env: str = "", timeout: float = 0.8) -> list[str] | None:
    headers = {}
    if api_key_env:
        token = os.environ.get(api_key_env, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    try:
        req = urllib.request.Request(f"{base_url.rstrip('/')}/models", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                items = data.get("data", [])
                return [m["id"] for m in items if isinstance(m, dict) and "id" in m]
    except Exception:
        return None
    return None


def probe_environment(
    ollama_url: str = "http://127.0.0.1:11434",
    openai_base_url: str = "http://127.0.0.1:1234/v1",
) -> dict:
    """Inspect OS, local embedding servers, WSL distros (on Windows), and NumPy availability."""
    ollama_models = _ping_ollama_url(ollama_url, timeout=0.6)
    openai_models = _ping_openai_url(openai_base_url, timeout=0.6)
    wsl_distros = detect_wsl_distros() if os.name == "nt" else []
    return {
        "os": platform.system(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "numpy": has_numpy(),
        "ollama_online": ollama_models is not None,
        "ollama_models": ollama_models or [],
        "wsl_distros": wsl_distros,
        "openai_compat_online": openai_models is not None,
        "openai_compat_models": openai_models or [],
    }


def _pick_chat_model(models: list[str]) -> str:
    for m in models:
        low = m.lower()
        if "embed" not in low and "bge" not in low and "minilm" not in low:
            return m
    return models[0] if models else ""


def pick_best_embed_model(models: list[str], fallback: str = DEFAULT_OLLAMA_EMBED_MODEL) -> str:
    """Select the strongest locally installed embedding model by priority order."""
    if not models:
        return fallback
    for pref in PREFERRED_OLLAMA_EMBED_MODELS:
        for m in models:
            ml = m.lower()
            base = ml.split(":", 1)[0]
            if ml == pref or base == pref or ml.startswith(pref + ":"):
                return m
    for m in models:
        low = m.lower()
        if "embed" in low or "bge" in low or "minilm" in low:
            return m
    return fallback


def format_embed_input(text: str, model: str, is_query: bool = False) -> str:
    """Apply model-family task instructions/prefixes expected by local embedding models."""
    body = text[:MAX_CHUNK_CHARS]
    low = (model or "").lower()
    if "nomic-embed" in low:
        return f"search_query: {body}" if is_query else f"search_document: {body}"
    if "qwen3-embedding" in low:
        if is_query:
            return f"Instruct: Given a code search query, retrieve relevant code snippets\nQuery: {body}"
        return body
    if "embeddinggemma" in low:
        return f"task: code retrieval | query: {body}" if is_query else f"title: none | text: {body}"
    if "e5" in low:
        return f"query: {body}" if is_query else f"passage: {body}"
    if any(tag in low for tag in ("bge-", "mxbai-embed", "snowflake-arctic-embed")):
        return f"Represent this sentence for searching relevant passages: {body}" if is_query else body
    return body


class EmbeddingClient:
    """Unified client for Ollama, Windows WSL Ollama, OpenAI-compatible servers, or None."""

    def __init__(self, cfg: GlobalConfig | None = None):
        self.cfg = cfg or GlobalConfig.load()

    def is_enabled(self) -> bool:
        return self.cfg.provider != "none"

    def _is_local_ollama_host(self) -> bool:
        try:
            parsed = urllib.parse.urlparse(self.cfg.ollama_url)
            host = (parsed.hostname or "").lower()
            port = parsed.port
        except Exception:
            return False
        return host in ("127.0.0.1", "localhost") and (port is None or port == 11434)

    def _openai_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.cfg.openai_api_key_env:
            token = os.environ.get(self.cfg.openai_api_key_env, "").strip()
            if token:
                headers["Authorization"] = f"Bearer {token}"
        return headers

    def ping(self, timeout: float = 0.8) -> list[str] | None:
        if self.cfg.provider == "none":
            return None
        if self.cfg.provider == "openai-compat":
            return _ping_openai_url(self.cfg.openai_base_url, self.cfg.openai_api_key_env, timeout=timeout)
        return _ping_ollama_url(self.cfg.ollama_url, timeout=timeout)

    def ensure_running(
        self,
        keep_alive: bool = False,
        retries: int = 24,
        ping_timeout: float = 0.8,
        allow_wake: bool = True,
    ) -> bool:
        if self.cfg.provider == "none":
            return False

        if self.cfg.provider == "openai-compat":
            models = self.ping(timeout=ping_timeout)
            if models is not None:
                return True
            # Some /v1 servers may omit /models; allow embedding call to attempt direct endpoint if configured remotely.
            parsed = urllib.parse.urlparse(self.cfg.openai_base_url)
            return (parsed.hostname or "").lower() not in ("127.0.0.1", "localhost")

        cache_key = f"{self.cfg.provider}:{self.cfg.ollama_url}:{self.cfg.wsl_distro}"
        now = time.time()
        use_wsl = self.cfg.provider == "ollama-wsl" and os.name == "nt" and self._is_local_ollama_host()
        keepalive_alive = _wsl_keepalive_proc is not None and _wsl_keepalive_proc.poll() is None

        if now - _last_provider_check.get(cache_key, 0.0) < 60 and (not keep_alive or keepalive_alive or not use_wsl):
            return True

        if self.ping(timeout=ping_timeout) is not None:
            _last_provider_check[cache_key] = now
            if keep_alive and not keepalive_alive and use_wsl:
                _spawn_wsl_keepalive(self.cfg.wsl_distro)
            return True

        if not allow_wake or not use_wsl:
            return False

        if not _spawn_wsl_keepalive(self.cfg.wsl_distro):
            return False

        for _ in range(retries):
            time.sleep(0.5)
            if self.ping(timeout=ping_timeout) is not None:
                _last_provider_check[cache_key] = time.time()
                return True
            if _wsl_keepalive_proc is not None and _wsl_keepalive_proc.poll() is not None:
                break
        return False

    def embed_one(
        self,
        text: str,
        model: str | None = None,
        retries: int = 3,
        keep_alive: bool = False,
        ollama_retries: int = 20,
        allow_wake: bool = True,
        is_query: bool = False,
    ) -> list[float]:
        if not self.ensure_running(keep_alive=keep_alive, retries=ollama_retries, allow_wake=allow_wake):
            raise RuntimeError(f"Embedding provider offline ({self.cfg.active_endpoint_label()})")

        if self.cfg.provider == "openai-compat":
            target_model = model or self.cfg.openai_embed_model
            formatted = format_embed_input(text, target_model, is_query=is_query)
            return self._embed_openai_one(formatted, target_model, retries=retries)
        target_model = model or self.cfg.embed_model
        formatted = format_embed_input(text, target_model, is_query=is_query)
        return self._embed_ollama_one(formatted, target_model, retries=retries)

    def _embed_openai_one(self, text: str, model: str, retries: int = 3) -> list[float]:
        url = f"{self.cfg.openai_base_url}/embeddings"
        headers = self._openai_headers()
        for attempt in range(retries):
            payload = json.dumps({"model": model, "input": text}).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    items = data.get("data") or []
                    if items and "embedding" in items[0]:
                        return [float(x) for x in items[0]["embedding"]]
                    raise ValueError("Empty OpenAI-compatible embedding response")
            except urllib.error.HTTPError as exc:
                if exc.code in (400, 413, 500) and len(text) > 200:
                    text = text[: len(text) // 2]
                    continue
                if attempt == retries - 1:
                    raise RuntimeError(f"OpenAI-compatible embedding failed ({exc})") from exc
                time.sleep(0.5)
            except Exception as exc:
                if attempt == retries - 1:
                    raise RuntimeError(f"OpenAI-compatible embedding failed ({exc})") from exc
                time.sleep(0.5)
        raise RuntimeError(f"OpenAI-compatible embedding failed at {url}")

    def _embed_ollama_one(self, text: str, model: str, retries: int = 3) -> list[float]:
        embed_url = f"{self.cfg.ollama_url}/api/embed"
        legacy_url = f"{self.cfg.ollama_url}/api/embeddings"
        use_legacy = False

        for attempt in range(retries):
            if use_legacy:
                url = legacy_url
                payload = json.dumps({"model": model, "prompt": text, "keep_alive": "10m"}).encode("utf-8")
            else:
                url = embed_url
                payload = json.dumps({"model": model, "input": text, "keep_alive": "10m"}).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if "embeddings" in data and data["embeddings"]:
                        return [float(x) for x in data["embeddings"][0]]
                    if "embedding" in data:
                        return [float(x) for x in data["embedding"]]
                    raise ValueError("Empty embedding response")
            except urllib.error.HTTPError as exc:
                if exc.code == 404 and not use_legacy:
                    use_legacy = True
                    continue
                if exc.code == 500 and len(text) > 200:
                    text = text[: len(text) // 2]
                    continue
                if attempt == retries - 1:
                    raise RuntimeError(f"Ollama embedding failed ({exc})") from exc
                time.sleep(0.5)
            except Exception as exc:
                if attempt == retries - 1:
                    raise RuntimeError(f"Ollama embedding failed ({exc})") from exc
                time.sleep(0.5)
        raise RuntimeError(f"Ollama embedding failed at {self.cfg.ollama_url}")

    def embed_batch(
        self,
        texts: list[str],
        model: str | None = None,
        batch_size: int = 16,
        keep_alive: bool = True,
        ollama_retries: int = 24,
        allow_wake: bool = True,
    ) -> list[list[float]]:
        if not texts:
            return []
        if not self.ensure_running(keep_alive=keep_alive, retries=ollama_retries, allow_wake=allow_wake):
            raise RuntimeError(f"Embedding provider offline ({self.cfg.active_endpoint_label()})")

        if self.cfg.provider == "openai-compat":
            target_model = model or self.cfg.openai_embed_model
            url = f"{self.cfg.openai_base_url}/embeddings"
            headers = self._openai_headers()
            results: list[list[float]] = []
            for i in range(0, len(texts), batch_size):
                batch = [format_embed_input(t, target_model, is_query=False) for t in texts[i : i + batch_size]]
                payload = json.dumps({"model": target_model, "input": batch}).encode("utf-8")
                req = urllib.request.Request(url, data=payload, headers=headers)
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        data = json.loads(resp.read().decode("utf-8", errors="replace"))
                        items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                        if len(items) != len(batch):
                            raise ValueError("OpenAI-compatible batch embedding count mismatch")
                        for item in items:
                            results.append([float(x) for x in item["embedding"]])
                        continue
                except Exception:
                    for item in batch:
                        results.append(self._embed_openai_one(item, target_model))
            return results

        target_model = model or self.cfg.embed_model
        embed_url = f"{self.cfg.ollama_url}/api/embed"
        results = []
        for i in range(0, len(texts), batch_size):
            batch = [format_embed_input(t, target_model, is_query=False) for t in texts[i : i + batch_size]]
            payload = json.dumps({"model": target_model, "input": batch, "keep_alive": "10m"}).encode("utf-8")
            req = urllib.request.Request(embed_url, data=payload, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    embs = data.get("embeddings")
                    if not isinstance(embs, list) or len(embs) != len(batch):
                        raise ValueError("Batch embedding count mismatch")
                    for emb in embs:
                        results.append([float(x) for x in emb])
                    continue
            except Exception:
                for item in batch:
                    results.append(self._embed_ollama_one(item, target_model))
        return results

    def resolve_llm_model(self, requested_model: str | None = None) -> str:
        if requested_model and requested_model.strip():
            return requested_model.strip()
        if self.cfg.llm_model:
            return self.cfg.llm_model
        models = self.ping(timeout=1.5) or []
        picked = _pick_chat_model(models)
        if not picked:
            raise RuntimeError(
                "No chat model configured or detected. Pass --model <name> or run `locrag setup`."
            )
        return picked

    def generate_answer(self, prompt: str, model: str | None = None) -> tuple[str, str]:
        if not self.is_enabled():
            raise RuntimeError(
                "Local LLM Q&A requires an active Ollama or OpenAI-compatible provider. Run `locrag setup`."
            )
        if not self.ensure_running(keep_alive=True):
            raise RuntimeError(f"Provider offline ({self.cfg.active_endpoint_label()})")

        chosen_model = self.resolve_llm_model(model)
        if self.cfg.provider == "openai-compat":
            url = f"{self.cfg.openai_base_url}/chat/completions"
            payload = json.dumps({
                "model": chosen_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1,
            }).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers=self._openai_headers())
            try:
                with urllib.request.urlopen(req, timeout=120) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    choices = data.get("choices") or []
                    msg = choices[0].get("message", {}) if choices else {}
                    return msg.get("content", ""), chosen_model
            except Exception as exc:
                raise RuntimeError(f"Failed calling OpenAI-compatible chat endpoint ({url}): {exc}") from exc

        url = f"{self.cfg.ollama_url}/api/generate"
        payload = json.dumps({"model": chosen_model, "prompt": prompt, "stream": False}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                return data.get("response", ""), chosen_model
        except Exception as exc:
            raise RuntimeError(f"Failed calling Ollama generate endpoint ({url}): {exc}") from exc
