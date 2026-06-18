from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import typer

from eidetic import keystore
from eidetic.adapters import hermes, opencode, openwebui
from eidetic.bifrost_client import BifrostClient

app = typer.Typer(help="eidetic — centralize LLM traffic through Bifrost into Postgres")

_ENV_PREFIX = "EIDETIC_"


def _env(key: str, default: str = "") -> str:
    return os.environ.get(f"{_ENV_PREFIX}{key}", default)


# ╔════════════════════════════════════════════════════════════════════╗
# ║  bootstrap                                                        ║
# ╚════════════════════════════════════════════════════════════════════╝


@app.command()
def bootstrap(
    bifrost_url: str = typer.Option(
        _env("BIFROST_URL", "http://localhost:8090"), "--bifrost-url", "-b", help="Bifrost gateway URL", show_default=False
    ),
    pg_host: str = typer.Option(
        _env("PG_HOST", "localhost"), "--pg-host", help="Postgres hostname", show_default=False
    ),
    pg_port: int = typer.Option(
        int(_env("PG_PORT", "5432")), "--pg-port", help="Postgres port", show_default=False
    ),
    pg_user: str = typer.Option(
        _env("PG_USER", "postgres"), "--pg-user", help="Postgres user", show_default=False
    ),
    pg_password: str = typer.Option(
        _env("PG_PASSWORD", ""), "--pg-password", prompt=True, hide_input=True, help="Postgres password"
    ),
    pg_db: str = typer.Option(
        _env("PG_DB", "bifrost"), "--pg-db", help="Postgres database name", show_default=False
    ),
    pg_ssl_mode: str = typer.Option(
        _env("PG_SSL_MODE", "verify-full"), "--pg-ssl-mode", help="Postgres SSL mode", show_default=False
    ),
    pg_ssl_cert: str = typer.Option(
        _env("PG_SSL_CERT", ""), "--pg-ssl-cert", help="Postgres SSL certificate path", show_default=False
    ),
    openrouter_key: str = typer.Option(
        _env("OPENROUTER_KEY", ""), "--or-key", help="OpenRouter API key (only if provider not yet registered)"
    ),
) -> None:
    """Phase 1: detect Bifrost, configure logs_store → Postgres, register OpenRouter provider."""

    bf = _bf_client(bifrost_url)

    typer.echo(f"🔍 Checking Bifrost at {bifrost_url}...")
    if not bf.is_alive():
        typer.echo("❌ Bifrost is not reachable. Start it first via Coolify.")
        raise typer.Exit(1)
    typer.echo("✅ Bifrost is running.")

    typer.echo(f"🛢️  Ensuring Postgres database '{pg_db}' exists...")
    _ensure_postgres_db(pg_host, pg_port, pg_user, pg_password, pg_db)
    typer.echo(f"✅ Database '{pg_db}' ready.")

    typer.echo("🔧 Configuring Bifrost logs_store → Postgres...")
    current_logs = bf.get_logs_store_config()
    if current_logs and current_logs.get("type") == "postgres":
        typer.echo("  logs_store already set to Postgres — skipping.")
    else:
        bf.set_logs_store_postgres(pg_host, pg_port, pg_user, pg_password, pg_db, pg_ssl_cert, pg_ssl_mode)
        container = _detect_bifrost_container()
        if container:
            typer.echo(f"  Updated config.db. Restart Bifrost: docker restart {container}")
        else:
            typer.echo("  Updated config.db. Restart the Bifrost container to apply changes.")

    if not bf.provider_exists("openrouter"):
        if not openrouter_key:
            typer.echo("❌ OpenRouter provider not registered and no --or-key provided.")
            raise typer.Exit(1)
        typer.echo("🔌 Registering OpenRouter provider...")
        bf.add_provider(
            "openrouter",
            [{"name": "openrouter-key-1", "value": openrouter_key, "models": ["*"], "weight": 1.0}],
        )
        typer.echo("✅ OpenRouter provider registered.")
    else:
        typer.echo("✅ OpenRouter provider already registered.")

    typer.echo()
    typer.echo("🎉 Bootstrap complete. Run `eidetic provision` to create virtual keys for each tool.")


# ╔════════════════════════════════════════════════════════════════════╗
# ║  provision                                                        ║
# ╚════════════════════════════════════════════════════════════════════╝

PROVISION_BUDGETS = {
    "opencode": {"max_limit": 10.0, "reset_duration": "1M"},
    "hermes": {"max_limit": 20.0, "reset_duration": "1M"},
    "openwebui": {"max_limit": 20.0, "reset_duration": "1M"},
}


@app.command()
def provision(
    tool: str = typer.Argument(..., help="Tool name: opencode, hermes, openwebui"),
    reset: bool = typer.Option(False, "--reset", help="Recreate the key even if one exists"),
) -> None:
    """Phase 2: create a Bifrost virtual key for a tool and store it securely."""

    bf = _bf_client()
    tool = tool.lower()

    if tool not in PROVISION_BUDGETS:
        typer.echo(f"❌ Unknown tool '{tool}'. Choose from: {', '.join(PROVISION_BUDGETS)}")
        raise typer.Exit(1)

    try:
        existing = keystore.retrieve(tool)
        if existing and not reset:
            typer.echo(f"ℹ️  Virtual key for '{tool}' already exists. Use --reset to recreate.")
            return
    except KeyError:
        pass

    existing_vk = _find_vk_by_name(bf, tool)
    if existing_vk and not reset:
        vk_value = existing_vk.get("value")
        if vk_value:
            keystore.store(tool, vk_value)
            typer.echo(f"🔑 Existing key for '{tool}' found in Bifrost API; stored locally.")
            return

    budget = PROVISION_BUDGETS[tool]
    payload = {
        "name": tool,
        "description": f"Virtual key for {tool} traffic",
        "provider_configs": [{"provider": "openrouter", "weight": 1.0, "allowed_models": ["*"]}],
        "budget": budget.copy(),
        "is_active": True,
    }

    typer.echo(f"🔑 Creating virtual key for '{tool}'...")
    result = bf.create_virtual_key(payload)

    vk_value = (
        result.get("value")
        or (result.get("virtual_key") or {}).get("value")
        or result.get("key")
    )
    if not vk_value:
        typer.echo(f"⚠️  Key created but couldn't extract value. API response: {json.dumps(result, indent=2)}")
        raise typer.Exit(1)

    keystore.store(tool, vk_value)
    typer.echo(f"✅ Virtual key for '{tool}' created and stored securely.")
    typer.echo(f"   Key: {vk_value[:16]}...")


# ╔════════════════════════════════════════════════════════════════════╗
# ║  swap                                                             ║
# ╚════════════════════════════════════════════════════════════════════╝


@app.command()
def swap(
    tool: str = typer.Argument(..., help="Tool name: opencode, hermes, openwebui"),
    model: str | None = typer.Option(None, "--model", "-m", help="Model ID (e.g. openrouter/anthropic/claude-sonnet-4)"),
    dry_run: bool = typer.Option(False, "--dry-run", "-n", help="Show what would change without writing"),
) -> None:
    """Phase 3: redirect a tool's LLM traffic through Bifrost using its virtual key."""

    tool = tool.lower()
    valid = ["opencode", "hermes", "openwebui"]
    if tool not in valid:
        typer.echo(f"❌ Unknown tool '{tool}'. Choose from: {', '.join(valid)}")
        raise typer.Exit(1)

    try:
        vk = keystore.retrieve(tool)
    except KeyError:
        typer.echo(f"❌ No virtual key stored for '{tool}'. Run `eidetic provision {tool}` first.")
        raise typer.Exit(1)

    model_arg = model

    if tool == "opencode":
        if dry_run:
            _show_dry_run("opencode", "~/.config/opencode/opencode.json", {
                "provider.openai.options.baseURL": "http://localhost:8090/openai",
                "provider.openai.options.apiKey": f"{vk[:16]}...",
                "model": model_arg,
            })
        else:
            opencode.swap(vk, model_arg)
            typer.echo("✅ opencode config updated at ~/.config/opencode/opencode.json")

    elif tool == "hermes":
        if dry_run:
            _show_dry_run("hermes", "~/.hermes/config.yaml", {
                "model.default": model_arg,
                "model.provider": "custom",
                "model.base_url": "http://localhost:8090/openai",
                "model.api_key": f"{vk[:16]}...",
            })
        else:
            hermes.swap(vk, model_arg)
            typer.echo("✅ Hermes config updated at ~/.hermes/config.yaml")

    elif tool == "openwebui":
        if dry_run:
            typer.echo("ℹ️  Open WebUI is Coolify-managed — environment variables would need manual update:")
            openwebui.swap(vk)
        else:
            openwebui.swap(vk)


# ╔════════════════════════════════════════════════════════════════════╗
# ║  status                                                            ║
# ╚════════════════════════════════════════════════════════════════════╝


@app.command()
def status() -> None:
    """Show the current state of all components."""

    bf = _bf_client()

    typer.echo("── Bifrost gateway ──────────────────────")
    alive = bf.is_alive()
    typer.echo(f"  Status: {'✅ running' if alive else '❌ not reachable'}")
    if alive:
        cfg = bf.get_config()
        logs_cfg = bf.get_logs_store_config() or {}
        typer.echo(f"  Logs store: {logs_cfg.get('type', 'unknown')}")
        typer.echo(f"  Content logging: {'enabled' if not cfg.get('client_config', {}).get('disable_content_logging') else '❌ disabled'}")

        for p in bf.list_providers():
            typer.echo(f"  Provider: {p['name']} ({p.get('status', 'unknown')})")

        vks = bf.list_virtual_keys()
        typer.echo(f"  Virtual keys: {len(vks)}")

    typer.echo()
    typer.echo("── Tools ────────────────────────────────")
    for t in ["opencode", "hermes", "openwebui"]:
        stored = _has_key(t)
        state = _tool_state(t)
        status_icon = "✅" if state.get("configured") else "⬜"
        vk_icon = "🔑" if stored else "⬜"
        typer.echo(f"  {t}: {vk_icon} key {status_icon} swapped  {state.get('base_url', '')}")

    typer.echo()
    typer.echo("── Postgres ─────────────────────────────")
    typer.echo("  Run: psql -h localhost -p 5432 -U postgres -d bifrost -c '\\dt'")


# ╔════════════════════════════════════════════════════════════════════╗
# ║  deploy-views                                                     ║
# ╚════════════════════════════════════════════════════════════════════╝


@app.command(name="deploy-views")
def deploy_views(
    pg_password: str = typer.Option(
        _env("PG_PASSWORD", ""), "--pg-password", prompt=True, hide_input=True, help="Postgres password"
    ),
    sql_dir: str = typer.Option("sql/views", "--sql-dir", help="Directory containing .sql view files"),
) -> None:
    """Deploy the SQL views to the bifrost Postgres database."""

    views_dir = Path(sql_dir)
    if not views_dir.is_dir():
        typer.echo(f"❌ SQL views directory not found: {sql_dir}")
        raise typer.Exit(1)

    pg_host = _env("PG_HOST", "localhost")
    pg_port = _env("PG_PORT", "5432")
    pg_user = _env("PG_USER", "postgres")
    pg_db = _env("PG_DB", "bifrost")

    for sql_file in sorted(views_dir.glob("*.sql")):
        typer.echo(f"📄 Deploying {sql_file.name}...")
        result = subprocess.run(
            [
                "psql", "-h", pg_host, "-p", pg_port, "-U", pg_user, "-d", pg_db,
            ],
            input=sql_file.read_text(),
            capture_output=True, text=True,
            env={**dict(**os.environ), "PGPASSWORD": pg_password},
        )
        if result.returncode != 0:
            typer.echo(f"  ❌ Error: {result.stderr.strip()}")
        else:
            typer.echo(f"  ✅ {sql_file.name} deployed.")

    typer.echo("🎉 Views deployed. Verify with: psql ... -d bifrost -c '\\dv'")


# ╔════════════════════════════════════════════════════════════════════╗
# ║  helpers                                                          ║
# ╚════════════════════════════════════════════════════════════════════╝


def _bf_client(url: str = "") -> BifrostClient:
    u = url or _env("BIFROST_URL", "http://localhost:8090")
    bf = BifrostClient()
    bf.cfg.base_url = u.rstrip("/")
    bf._http.base_url = bf.cfg.base_url
    return bf


def _has_key(tool: str) -> bool:
    try:
        return bool(keystore.retrieve(tool))
    except KeyError:
        return False


def _tool_state(tool: str) -> dict:
    try:
        if tool == "opencode":
            return opencode.current_state() or {}
        if tool == "hermes":
            return hermes.current_state() or {}
        if tool == "openwebui":
            return openwebui.current_state() or {}
    except Exception:
        return {"configured": False, "error": "check failed"}
    return {}


def _find_vk_by_name(bf: BifrostClient, name: str) -> dict | None:
    try:
        for vk in bf.list_virtual_keys():
            if vk.get("name") == name:
                return vk
    except Exception:
        pass
    return None


def _ensure_postgres_db(host: str, port: int, user: str, password: str, db_name: str) -> None:
    env = {"PGPASSWORD": password}
    args = ["psql", "-h", host, "-p", str(port), "-U", user, "-t", "-c"]

    def psql(sql: str) -> subprocess.CompletedProcess:
        return subprocess.run([*args, sql], capture_output=True, text=True, env=env)

    if psql(f"SELECT 1 FROM pg_database WHERE datname = '{db_name}'").stdout.strip() == "1":
        return

    result = psql(f'CREATE DATABASE "{db_name}" WITH ENCODING "UTF8"')
    if result.returncode != 0:
        typer.echo(f"⚠️  Could not create database: {result.stderr.strip()}")
        raise typer.Exit(1)


def _detect_bifrost_container() -> str | None:
    try:
        out = subprocess.check_output(
            ["docker", "ps", "--format", "{{.Names}}", "--filter", "ancestor=maximhq/bifrost"],
            text=True,
        ).strip()
        return out.splitlines()[0] if out else None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def _show_dry_run(tool: str, path: str, changes: dict[str, str]) -> None:
    typer.echo(f"ℹ️  [dry-run] Would update {tool} config at {path}")
    for k, v in changes.items():
        typer.echo(f"     {k} = {v}")


if __name__ == "__main__":
    app()
