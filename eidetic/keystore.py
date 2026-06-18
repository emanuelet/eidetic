from __future__ import annotations

import json
import stat
from pathlib import Path

SERVICE = "eidetic"
_CONFIG_DIR = Path.home() / ".config" / "eidetic"
_STORE_PATH = _CONFIG_DIR / "keys.json"


def _ensure_store() -> dict[str, str]:
    if not _STORE_PATH.exists():
        return {}
    raw = _STORE_PATH.read_text()
    if not raw.strip():
        return {}
    return json.loads(raw)


def _write_store(store: dict[str, str]) -> None:
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    _STORE_PATH.write_text(json.dumps(store, indent=2) + "\n")
    # Restrict to owner read/write only
    _STORE_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)


def store(tool: str, value: str) -> None:
    store_data = _ensure_store()
    store_data[tool] = value
    _write_store(store_data)


def retrieve(tool: str) -> str:
    store_data = _ensure_store()
    val = store_data.get(tool)
    if val is None:
        raise KeyError(f"no virtual key stored for tool '{tool}'")
    return val


def delete(tool: str) -> None:
    store_data = _ensure_store()
    store_data.pop(tool, None)
    _write_store(store_data)


def list_keys() -> dict[str, bool]:
    store = _ensure_store()
    known = ["opencode", "hermes", "openwebui"]
    return {t: t in store for t in known}
