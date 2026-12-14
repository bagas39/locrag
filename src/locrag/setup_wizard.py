# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 bagas39
"""Interactive and non-interactive setup wizard for local embedding providers."""

import os
import sys

from .config import GlobalConfig, get_global_config_path
from .constants import (
    DEFAULT_OLLAMA_EMBED_MODEL,
    DEFAULT_OLLAMA_URL,
    DEFAULT_OPENAI_BASE_URL,
    DEFAULT_OPENAI_EMBED_MODEL,
    DEFAULT_OPENAI_KEY_ENV,
)
from .embeddings import pick_best_embed_model, probe_environment


def run_setup(
    interactive: bool = True,
    provider: str | None = None,
    ollama_url: str | None = None,
    wsl_distro: str | None = None,
    embed_model: str | None = None,
    openai_base_url: str | None = None,
    openai_api_key_env: str | None = None,
    openai_embed_model: str | None = None,
    llm_model: str | None = None,
) -> dict:
    current = GlobalConfig.load()
    probe = probe_environment(
        ollama_url=ollama_url or current.ollama_url,
        openai_base_url=openai_base_url or current.openai_base_url,
    )

    if not interactive or provider is not None:
        chosen_provider = provider or ("ollama" if probe["ollama_online"] else current.provider)
        detected_model = (
            pick_best_embed_model(probe["ollama_models"], current.embed_model or DEFAULT_OLLAMA_EMBED_MODEL)
            if probe["ollama_online"]
            else (current.embed_model or DEFAULT_OLLAMA_EMBED_MODEL)
        )
        cfg = GlobalConfig(
            provider=chosen_provider,
            ollama_url=ollama_url or current.ollama_url,
            wsl_distro=wsl_distro if wsl_distro is not None else current.wsl_distro,
            embed_model=embed_model or detected_model,
            llm_model=llm_model if llm_model is not None else current.llm_model,
            openai_base_url=openai_base_url or current.openai_base_url,
            openai_api_key_env=openai_api_key_env or current.openai_api_key_env,
            openai_embed_model=openai_embed_model or current.openai_embed_model,
        )
        saved_path = cfg.save()
        msg = f"[OK] Saved locrag config to {saved_path}\nProvider: {cfg.active_endpoint_label()}"
        print(msg)
        return {"config": cfg.to_dict(), "path": str(saved_path), "probe": probe}

    if not sys.stdin.isatty():
        print("[!] Non-interactive terminal detected. Pass --provider <ollama|ollama-wsl|openai-compat|none>.", file=sys.stderr)
        sys.exit(1)

    print("=== locrag Environment Probe ===")
    print(f"OS / Arch     : {probe['os']} ({probe['machine']}), Python {probe['python']}")
    print(f"NumPy FastMath: {'available' if probe['numpy'] else 'not installed (using pure-Python fallback)'}")
    print(f"Native Ollama : {'ONLINE (' + ', '.join(probe['ollama_models'][:5]) + ')' if probe['ollama_online'] else 'offline/not detected'}")
    if os.name == "nt":
        print(f"WSL Distros   : {', '.join(probe['wsl_distros']) if probe['wsl_distros'] else 'none detected'}")
    print(f"LM Studio/v1  : {'ONLINE (' + ', '.join(probe['openai_compat_models'][:4]) + ')' if probe['openai_compat_online'] else 'not detected at 127.0.0.1:1234'}")

    print("\nSelect embedding mode:")
    options: list[tuple[str, str]] = [
        ("ollama", "Native Ollama (macOS / Linux / Windows native, 0 cloud tokens)"),
    ]
    if os.name == "nt":
        distro_hint = ", ".join(probe["wsl_distros"]) if probe["wsl_distros"] else "auto/default"
        options.append(("ollama-wsl", f"Ollama inside Windows WSL (distros: {distro_hint})"))
    options.append(("openai-compat", "OpenAI-compatible endpoint (LM Studio, llama.cpp, vLLM, or OpenAI)"))
    options.append(("none", "Zero-Ollama / Low-RAM mode (instant keyword + symbol navigation, 0 extra RAM)"))

    for idx, (_key, label) in enumerate(options, 1):
        print(f"  [{idx}] {label}")

    default_choice = "1"
    if probe["openai_compat_online"] and not probe["ollama_online"]:
        default_choice = str(next(i for i, (k, _) in enumerate(options, 1) if k == "openai-compat"))
    elif not probe["ollama_online"] and not probe["wsl_distros"]:
        default_choice = str(len(options))

    raw_choice = input(f"\nChoice [{default_choice}]: ").strip() or default_choice
    try:
        idx = int(raw_choice) - 1
        chosen_provider = options[idx][0]
    except Exception:
        chosen_provider = options[int(default_choice) - 1][0]

    chosen_ollama_url = current.ollama_url or DEFAULT_OLLAMA_URL
    chosen_wsl = current.wsl_distro
    chosen_embed = (
        pick_best_embed_model(probe["ollama_models"], current.embed_model or DEFAULT_OLLAMA_EMBED_MODEL)
        if probe["ollama_online"]
        else (current.embed_model or DEFAULT_OLLAMA_EMBED_MODEL)
    )
    chosen_openai_url = current.openai_base_url or DEFAULT_OPENAI_BASE_URL
    chosen_openai_env = current.openai_api_key_env or DEFAULT_OPENAI_KEY_ENV
    chosen_openai_model = current.openai_embed_model or DEFAULT_OPENAI_EMBED_MODEL

    if chosen_provider in ("ollama", "ollama-wsl"):
        chosen_ollama_url = input(f"Ollama URL [{chosen_ollama_url}]: ").strip() or chosen_ollama_url
        chosen_embed = input(f"Embedding model [{chosen_embed}]: ").strip() or chosen_embed
        if chosen_provider == "ollama-wsl":
            default_distro = chosen_wsl or (probe["wsl_distros"][0] if probe["wsl_distros"] else "")
            prompt_d = f"WSL distro name [{default_distro or 'default'}]: "
            entered = input(prompt_d).strip()
            chosen_wsl = entered if entered else default_distro
    elif chosen_provider == "openai-compat":
        chosen_openai_url = input(f"Base URL [{chosen_openai_url}]: ").strip() or chosen_openai_url
        chosen_openai_model = input(f"Embedding model [{chosen_openai_model}]: ").strip() or chosen_openai_model
        chosen_openai_env = input(f"API key env var name [{chosen_openai_env}]: ").strip() or chosen_openai_env

    cfg = GlobalConfig(
        provider=chosen_provider,
        ollama_url=chosen_ollama_url,
        wsl_distro=chosen_wsl,
        embed_model=chosen_embed,
        llm_model=current.llm_model,
        openai_base_url=chosen_openai_url,
        openai_api_key_env=chosen_openai_env,
        openai_embed_model=chosen_openai_model,
    )
    saved_path = cfg.save(get_global_config_path())
    print(f"\n[OK] Saved configuration to: {saved_path}")
    print(f"Active provider: {cfg.active_endpoint_label()}")
    print("Verify inside any repository with: locrag status")
    return {"config": cfg.to_dict(), "path": str(saved_path), "probe": probe}
