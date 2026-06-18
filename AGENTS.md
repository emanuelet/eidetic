# AGENTS.md

This project is a Python CLI built with `typer`. Dependencies are managed by `uv`; run `uv sync` to install. Ruff is used for linting.

## Commands

- `uv run eidetic <command>` — run the CLI
- `uv run eidetic --help` — list commands
- `uv run ruff check eidetic/` — lint

## Structure

- `eidetic/cli.py` — typer entrypoint (5 commands)
- `eidetic/bifrost_client.py` — Bifrost REST API wrapper
- `eidetic/keystore.py` — JSON file keystore at `~/.config/eidetic/keys.json`
- `eidetic/adapters/` — per-tool config read/write
- `sql/views/` — Postgres views deployed via `eidetic deploy-views`
