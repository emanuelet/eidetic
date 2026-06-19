from __future__ import annotations

import json
from pathlib import Path

OPCODE_CONFIG_PATH = Path.home() / ".config" / "opencode" / "opencode.json"


def read_config() -> dict:
    if not OPCODE_CONFIG_PATH.exists():
        return {}
    return json.loads(OPCODE_CONFIG_PATH.read_text())


def write_config(cfg: dict) -> None:
    OPCODE_CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n")


def swap(virtual_key: str, model: str) -> None:
    cfg = read_config()

    cfg["provider"] = {
        "openrouter": {
            "name": "Bifrost",
            "options": {
                "baseURL": "http://localhost:8090/v1",
                "apiKey": virtual_key,
            },
            **({"models": {model: {}}} if model else {}),
        }
    }
    if model:
        cfg["model"] = model

    write_config(cfg)


def current_state() -> dict | None:
    cfg = read_config()
    prov = cfg.get("provider", {})
    openai_block = prov.get("openrouter", {})
    if not openai_block.get("options", {}).get("apiKey"):
        return None
    return {
        "configured": True,
        "base_url": openai_block["options"].get("baseURL"),
        "api_key_set": bool(openai_block["options"].get("apiKey")),
        "model": cfg.get("model"),  
    }
