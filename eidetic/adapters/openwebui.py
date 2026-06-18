from __future__ import annotations

OPENWEBUI_VARS = {
    "OPENAI_API_BASE_URLS": "http://localhost:8080/v1",
    "OPENAI_API_KEYS": "",
}


def swap(virtual_key: str) -> None:
    """Print instructions for Open WebUI since it's Coolify-managed."""
    print()
    print("Open WebUI is managed by Coolify — set these environment variables")
    print("in the Coolify dashboard for the Open WebUI service:")
    print()
    print(f"  OPENAI_API_BASE_URLS={OPENWEBUI_VARS['OPENAI_API_BASE_URLS']}")
    print(f"  OPENAI_API_KEYS={virtual_key}")
    print()
    print("Then restart the Open WebUI service from Coolify.")
    print()
    print("(Alternatively, go to Admin Settings → Connections → OpenAI →")
    print("Add Connection, set URL and API Key manually.)")


def current_state() -> dict | None:
    container = _find_openwebui_container()
    if not container:
        return {"configured": False, "error": "Open WebUI container not found"}

    env = _get_container_env(container)
    keys = env.get("OPENAI_API_KEYS", "")
    urls = env.get("OPENAI_API_BASE_URLS", "")
    configured = bool(keys) and "bifrost" not in urls.lower()

    return {
        "configured": configured,
        "container": container,
        "base_urls": urls,
        "api_key_set": bool(keys),
    }


def _find_openwebui_container() -> str | None:
    import subprocess

    try:
        out = subprocess.check_output(
            ["docker", "ps", "--format", "{{.Names}}", "--filter", "ancestor=openwebui"],
            text=True,
        ).strip()
        if out:
            return out.splitlines()[0]
    except subprocess.CalledProcessError:
        pass

    try:
        out = subprocess.check_output(
            ["docker", "ps", "--format", "{{.Names}}"],
            text=True,
        )
        for name in out.splitlines():
            if "openwebui" in name.lower():
                return name
    except subprocess.CalledProcessError:
        pass

    return None


def _get_container_env(container: str) -> dict[str, str]:
    import subprocess

    try:
        out = subprocess.check_output(
            ["docker", "inspect", container, "--format", "{{json .Config.Env}}"],
            text=True,
        )
        import json

        pairs = json.loads(out)
        result: dict[str, str] = {}
        for p in pairs:
            if "=" in p:
                k, v = p.split("=", 1)
                result[k] = v
        return result
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return {}
