from __future__ import annotations

from pathlib import Path

import yaml

HERMES_CONFIG_PATH = Path.home() / ".hermes" / "config.yaml"

MODEL_KEY = "model"


def read_config() -> dict:
    if not HERMES_CONFIG_PATH.exists():
        return {}
    return yaml.safe_load(HERMES_CONFIG_PATH.read_text()) or {}


def write_config(cfg: dict) -> None:
    HERMES_CONFIG_PATH.write_text(yaml.dump(cfg, default_flow_style=False, sort_keys=False))


def swap(virtual_key: str, model: str) -> None:
    cfg = read_config()

    cfg[MODEL_KEY] = {
        "default": model,
        "provider": "custom",
        "base_url": "http://localhost:8090/openai",
        "api_key": virtual_key,
        "api_mode": "chat_completions",
    }
    cfg["provider"] = "custom"

    # Remove any direct openrouter key ref so it doesn't interfere
    cfg.pop("openrouter", None)

    write_config(cfg)


def current_state() -> dict | None:
    cfg = read_config()
    model_block = cfg.get(MODEL_KEY, {})
    if model_block.get("provider") != "custom" or not model_block.get("api_key"):
        return None
    return {
        "configured": True,
        "base_url": model_block.get("base_url"),
        "api_key_set": bool(model_block.get("api_key")),
        "model": model_block.get("default"),
        "provider": model_block.get("provider"),
    }
