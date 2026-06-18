from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any

import httpx

BASE_HEADERS = {"Content-Type": "application/json"}


@dataclass
class BifrostConfig:
    base_url: str
    admin_username: str = ""
    admin_password: str = ""
    logs_store_sqlite_path: str | None = None


class BifrostClient:
    def __init__(self, cfg: BifrostConfig | None = None) -> None:
        self.cfg = cfg or BifrostConfig(base_url="http://localhost:8090")
        self._http = httpx.Client(base_url=self.cfg.base_url, headers=BASE_HEADERS)
        self._logs_store_sqlite_path = self.cfg.logs_store_sqlite_path or _detect_config_db_path()

    # ── helpers ──────────────────────────────────────────────────────

    def _check(self, r: httpx.Response) -> dict[str, Any]:
        if not r.is_success:
            body = r.text[:500]
            raise RuntimeError(f"Bifrost API error {r.status_code}: {body}")
        return r.json()

    # ── health / config ───────────────────────────────────────────────

    def is_alive(self) -> bool:
        try:
            r = self._http.get("/api/config", timeout=5)
            return r.is_success
        except httpx.ConnectError:
            return False

    def get_config(self) -> dict[str, Any]:
        return self._http.get("/api/config", timeout=5).json()

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        return self._check(self._http.put("/api/config", json=patch, timeout=10))

    # ── providers ─────────────────────────────────────────────────────

    def list_providers(self) -> list[dict[str, Any]]:
        data = self._check(self._http.get("/api/providers", timeout=5))
        return data.get("providers", [])

    def add_provider(self, provider: str, keys: list[dict[str, Any]]) -> dict[str, Any]:
        return self._check(
            self._http.post("/api/providers", json={"provider": provider, "keys": keys}, timeout=10)
        )

    def provider_exists(self, name: str) -> bool:
        return any(p["name"] == name for p in self.list_providers())

    # ── virtual keys ──────────────────────────────────────────────────

    def create_virtual_key(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._check(
            self._http.post("/api/governance/virtual-keys", json=payload, timeout=10)
        )

    def list_virtual_keys(self) -> list[dict[str, Any]]:
        data = self._check(self._http.get("/api/governance/virtual-keys", timeout=5))
        return data.get("virtual_keys") or []

    # ── logs_store (SQLite config.db manipulation via Bifrost's own DB) ──

    def get_logs_store_config(self) -> dict[str, Any] | None:
        import sqlite3

        try:
            conn = sqlite3.connect(self._logs_store_sqlite_path)
            row = conn.execute("SELECT config FROM config_log_store ORDER BY id DESC LIMIT 1").fetchone()
            conn.close()
            return json.loads(row[0]) if row else None
        except (sqlite3.OperationalError, FileNotFoundError):
            return None

    def set_logs_store_postgres(
        self, host: str, port: int, user: str, password: str, db_name: str, ssl_root_cert: str , ssl_mode: str = "disable"
    ) -> None:
        import sqlite3

        cfg = {
            "enabled": True,
            "type": "postgres",
            "retention_days": 365,
            "config": {
                "host": host,
                "port": str(port),
                "user": user,
                "password": password,
                "db_name": db_name,
                "ssl_mode": ssl_mode,
                "sslrootcert": ssl_root_cert
            },
        }
        conn = sqlite3.connect(self._logs_store_sqlite_path)
        row = conn.execute("SELECT id FROM config_log_store ORDER BY id DESC LIMIT 1").fetchone()
        if row:
            conn.execute(
                "UPDATE config_log_store SET type = 'postgres', config = ?, updated_at = ? WHERE id = ?",
                (json.dumps(cfg), _ts(), row[0]),
            )
        else:
            conn.execute(
                "INSERT INTO config_log_store (enabled, type, config, created_at, updated_at) VALUES (1, 'postgres', ?, ?, ?)",
                (json.dumps(cfg), _ts(), _ts()),
            )
        conn.execute(
            "UPDATE governance_config SET value = ? WHERE key = 'restart_required'",
            (json.dumps({"required": True, "reason": "logs_store changed to postgres"}),),
        )
        conn.commit()
        conn.close()

    def require_restart(self, reason: str) -> None:
        import sqlite3

        conn = sqlite3.connect(self._logs_store_sqlite_path)
        conn.execute(
            "UPDATE governance_config SET value = ? WHERE key = 'restart_required'",
            (json.dumps({"required": True, "reason": reason}),),
        )
        conn.commit()
        conn.close()


def _detect_config_db_path() -> str | None:
    path = os.environ.get("EIDETIC_LOGS_STORE_SQLITE_PATH")
    if path:
        return path
    try:
        result = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}", "--filter", "ancestor=maximhq/bifrost"],
            capture_output=True, text=True,
        )
        name = result.stdout.strip().splitlines()[0] if result.stdout.strip() else None
        if name:
            mount = subprocess.check_output(
                ["docker", "inspect", name, "--format", "{{(index .Mounts 0).Source}}"],
                text=True,
            ).strip()
            if mount:
                return f"{mount}/data/config.db"
    except (subprocess.CalledProcessError, FileNotFoundError, IndexError):
        pass
    return None


def _ts() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f+00:00")
