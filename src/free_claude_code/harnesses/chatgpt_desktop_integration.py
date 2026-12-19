"""Manage FCC's ChatGPT Desktop MCP endpoint state.

The ChatGPT desktop app keeps no local model-gateway configuration (unlike
Claude Desktop's config library or DSH Desktop's provider files), so this
integration cannot rewrite a client file. Enabling it records FCC's choice in
its own state and turns on the local MCP endpoint; the user then registers
that endpoint in ChatGPT's plugin UI. The status therefore reports the
endpoint state honestly rather than a client-side connection.
"""

import os
import sys
from pathlib import Path

from free_claude_code.core.json_types import JsonObject
from free_claude_code.harnesses.config_file import atomic_write_text, decode_json

__all__ = [
    "ChatgptDesktopIntegrationError",
    "configure",
    "disable",
    "installed",
    "is_enabled",
    "status",
]


class ChatgptDesktopIntegrationError(ValueError):
    """The local endpoint state cannot be read or written safely."""


_SYSTEM_APPLICATIONS = Path("/Applications")


def installed() -> bool:
    """Report whether the ChatGPT desktop app exists for this user."""

    home = Path.home()
    if sys.platform == "darwin":
        candidates = (
            _SYSTEM_APPLICATIONS / "ChatGPT.app" / "Contents/MacOS/ChatGPT",
            home / "Applications" / "ChatGPT.app" / "Contents/MacOS/ChatGPT",
        )
    elif sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local"
        candidates = (Path(local) / "Programs" / "ChatGPT" / "ChatGPT.exe",)
    else:
        # OpenAI ships no official ChatGPT desktop app for other platforms.
        return False
    return any(candidate.is_file() for candidate in candidates)


def _read_state(path: Path) -> JsonObject | None:
    """Return the endpoint state document, or None when absent."""

    try:
        document: object = decode_json(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise ChatgptDesktopIntegrationError(
            f"Invalid ChatGPT Desktop endpoint state at {path}: {error}"
        ) from None
    if not isinstance(document, dict):
        raise ChatgptDesktopIntegrationError(
            f"ChatGPT Desktop endpoint state at {path} must be an object."
        )
    return dict(document)


def is_enabled(path: Path) -> bool:
    """Report whether the MCP endpoint is enabled for ChatGPT Desktop."""

    document = _read_state(path)
    return document is not None and document.get("enabled") is True


def status(path: Path, proxy_root_url: str) -> JsonObject:
    """Return the card payload: endpoint state, app presence, and URL."""

    return {
        "connected": is_enabled(path),
        "installed": installed(),
        "paths": {"endpoint_state": str(path)},
        "mcp_url": f"{proxy_root_url.rstrip('/')}/mcp",
    }


def configure(
    path: Path, proxy_root_url: str, connected: bool | None = None
) -> JsonObject:
    """Enable, disable, or only report the ChatGPT Desktop endpoint state."""

    if connected is True:
        atomic_write_text(path, '{"enabled": true}\n', private=True)
    elif connected is False:
        path.unlink(missing_ok=True)
    return status(path, proxy_root_url)


def refresh_connected(path: Path) -> bool:
    """Re-assert the endpoint state; nothing client-side changes."""

    return False


def disable(path: Path) -> bool:
    """Remove the endpoint state during uninstall; report whether it existed."""

    try:
        path.unlink()
    except FileNotFoundError:
        return False
    except OSError as error:
        raise ChatgptDesktopIntegrationError(
            f"Could not remove the ChatGPT Desktop endpoint state at {path}: {error}"
        ) from None
    return True
