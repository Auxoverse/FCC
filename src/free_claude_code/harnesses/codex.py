"""Shared Codex provider configuration and native launch preparation."""

import json
import os
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from free_claude_code.application.model_catalog import (
    CatalogModel,
    catalog_wire_slug_for_ref,
)
from free_claude_code.config.server_urls import proxy_v1_url
from free_claude_code.harnesses.environment import client_environment

from .codex_model_catalog import build_codex_model_catalog
from .launch import PreparedLaunch
from .resources import LaunchResources

PRINT_PROXY_AUTH_TOKEN_FLAG = "--print-proxy-auth-token"
CODEX_INSTALL_HINT = "Install Codex with: npm install -g @openai/codex"
_SYSTEM_CODEX_PATHS = (
    Path("/opt/homebrew/bin/codex"),
    Path("/usr/local/bin/codex"),
)
_STRIPPED_CODEX_ENV_KEYS = frozenset(
    {
        "OPENAI_API_KEY",
        "OPENAI_BASE_URL",
        "OPENAI_API_BASE",
        "OPENAI_ORG_ID",
        "OPENAI_ORGANIZATION",
        "CODEX_API_KEY",
        "CODEX_INTERNAL_ORIGINATOR_OVERRIDE",
        "CODEX_PERMISSION_PROFILE",
        "CODEX_SHELL",
        "CODEX_THREAD_ID",
    }
)


def _executable_file(path: Path) -> bool:
    return path.is_file() and (os.name == "nt" or os.access(path, os.X_OK))


def _nvm_codex_candidates(home: Path) -> list[Path]:
    root = Path(os.environ.get("NVM_DIR") or home / ".nvm")
    versions_root = root / "versions" / "node"
    try:
        versions = list(versions_root.iterdir())
    except OSError:
        return []
    parsed: list[tuple[tuple[int, int, int], Path]] = []
    for directory in versions:
        match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", directory.name)
        if match is not None:
            version = (int(match[1]), int(match[2]), int(match[3]))
            parsed.append((version, directory / "bin/codex"))
    parsed.sort(key=lambda item: item[0], reverse=True)
    return [candidate for _, candidate in parsed]


def resolve_codex_binary(binary: str | None = None) -> str | None:
    """Resolve an explicit, PATH-provided, or user-local Codex executable."""

    if binary:
        return binary
    if found := shutil.which("codex"):
        return found
    home = Path.home()
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local"
        candidates = [
            Path(local) / "Programs/OpenAI/Codex/bin/codex.cmd",
            Path(local) / "Programs/OpenAI/Codex/bin/codex.exe",
        ]
    else:
        candidates = [
            home / ".local/bin/codex",
            home / ".codex/bin/codex",
            *_SYSTEM_CODEX_PATHS,
            *_nvm_codex_candidates(home),
        ]
    for candidate in candidates:
        if _executable_file(candidate):
            return str(candidate)
    return None


def codex_process_environment(
    binary_path: str, base_env: Mapping[str, str]
) -> dict[str, str]:
    """Expose Codex and its neighboring FCC command to the child process."""

    env = dict(base_env)
    binary = Path(binary_path)
    if not binary.is_absolute():
        return env
    entries: list[str] = []
    for directory in (binary.parent, Path(sys.executable).parent):
        value = str(directory)
        if value not in entries:
            entries.append(value)
    existing = env.get("PATH", "")
    if existing:
        entries.append(existing)
    env["PATH"] = os.pathsep.join(entries)
    return env


def codex_config_values(
    *, api_url: str, model: str | None = None
) -> dict[str, str | int | list[str]]:
    """Shared configuration for the FCC Responses provider."""

    values: dict[str, str | int | list[str]] = {
        "model_provider": "fcc",
        "model_providers.fcc.name": "Free Claude Code",
        "model_providers.fcc.base_url": proxy_v1_url(api_url),
        "model_providers.fcc.auth.command": "fcc-codex",
        "model_providers.fcc.auth.args": [PRINT_PROXY_AUTH_TOKEN_FLAG],
        "model_providers.fcc.wire_api": "responses",
        # Wait about 25 days for FCC recovery; zero would time out immediately.
        "model_providers.fcc.stream_idle_timeout_ms": 2_147_483_647,
    }
    if model:
        values["model"] = model
    return values


def codex_config_args(*, api_url: str, model: str | None = None) -> list[str]:
    """Build native TOML overrides for the FCC Responses provider."""
    values = codex_config_values(api_url=api_url, model=model)
    return [
        arg
        for key, value in values.items()
        for arg in ("-c", f"{key}={json.dumps(value)}")
    ]


def prepare_codex_launch(
    *,
    binary_path: str,
    proxy_root_url: str,
    model: str,
    models: Sequence[CatalogModel],
    base_env: Mapping[str, str],
    args: Sequence[str],
    files: LaunchResources,
) -> PreparedLaunch:
    catalog_path = files.write_json(
        "model-catalog.json", build_codex_model_catalog(models)
    )
    configuration = codex_config_args(
        api_url=proxy_root_url,
        model=catalog_wire_slug_for_ref(models, model),
    )
    return PreparedLaunch(
        [
            binary_path,
            *configuration,
            "-c",
            f"model_catalog_json={json.dumps(str(catalog_path))}",
            *args,
        ],
        client_environment(
            codex_process_environment(binary_path, base_env),
            proxy_root_url=proxy_root_url,
            remove_keys=tuple(_STRIPPED_CODEX_ENV_KEYS),
            remove_prefixes=("OPENAI_",),
        ),
    )
