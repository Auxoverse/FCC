"""FCC's ChatGPT Desktop endpoint state is written, read, and removed alone."""

import json
import os
import stat
from pathlib import Path

import pytest

from free_claude_code.harnesses import chatgpt_desktop_integration as desktop

URL = "http://127.0.0.1:8182"


def flag_at(root: Path) -> Path:
    return root / "integrations" / "chatgpt-desktop.json"


def test_status_reports_disabled_endpoint_and_local_url(tmp_path: Path) -> None:
    result = desktop.status(flag_at(tmp_path), URL)
    assert result["connected"] is False
    assert result["installed"] in (True, False)
    assert result["mcp_url"] == "http://127.0.0.1:8182/mcp"
    assert result["paths"]["endpoint_state"] == str(flag_at(tmp_path))


def test_status_leaves_no_state_behind(tmp_path: Path) -> None:
    desktop.status(flag_at(tmp_path), URL)
    assert not flag_at(tmp_path).exists()


def test_connect_writes_the_enable_flag(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    result = desktop.configure(path, URL, connected=True)
    assert result["connected"] is True
    assert desktop.is_enabled(path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"enabled": True}


def test_connect_is_idempotent(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    desktop.configure(path, URL, connected=True)
    first = path.read_bytes()
    desktop.configure(path, URL, connected=True)
    assert path.read_bytes() == first


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes only")
def test_connect_keeps_the_state_private(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    desktop.configure(path, URL, connected=True)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_disconnect_removes_the_enable_flag(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    desktop.configure(path, URL, connected=True)
    result = desktop.configure(path, URL, connected=False)
    assert result["connected"] is False
    assert not path.exists()
    assert not desktop.is_enabled(path)


def test_disconnect_without_state_is_a_noop(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    desktop.configure(path, URL, connected=False)
    assert not path.exists()


def test_refresh_never_changes_state(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    desktop.configure(path, URL, connected=True)
    before = path.read_bytes()
    assert desktop.refresh_connected(path) is False
    assert path.read_bytes() == before
    assert desktop.refresh_connected(flag_at(tmp_path)) is False


def test_disable_reports_removal_only_once(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    desktop.configure(path, URL, connected=True)
    assert desktop.disable(path) is True
    assert desktop.disable(path) is False


def test_disabled_flag_file_reads_as_disconnected(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text('{"enabled": false}\n', encoding="utf-8")
    assert desktop.status(path, URL)["connected"] is False


def test_invalid_state_is_refused_not_guessed(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(desktop.ChatgptDesktopIntegrationError):
        desktop.is_enabled(path)
    with pytest.raises(desktop.ChatgptDesktopIntegrationError):
        desktop.status(path, URL)
    assert path.read_text(encoding="utf-8") == "not json"


def test_non_object_state_is_refused(tmp_path: Path) -> None:
    path = flag_at(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(desktop.ChatgptDesktopIntegrationError):
        desktop.is_enabled(path)


def _create_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")


def test_macos_application_support_data_alone_is_not_chatgpt_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(desktop, "_SYSTEM_APPLICATIONS", tmp_path / "Applications")
    (
        tmp_path / "Library/Application Support/com.openai.chat/app_pairing_extensions"
    ).mkdir(parents=True)
    assert desktop.installed() is False


@pytest.mark.parametrize("location", ["system", "user"])
def test_macos_chatgpt_app_bundle_counts_as_installed(
    location: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desktop.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    system_apps = tmp_path / "SystemApplications"
    user_apps = tmp_path / "Applications"
    monkeypatch.setattr(desktop, "_SYSTEM_APPLICATIONS", system_apps)
    target = system_apps if location == "system" else user_apps
    _create_file(target / "ChatGPT.app/Contents/MacOS/ChatGPT")
    assert desktop.installed() is True


def test_windows_roaming_data_alone_is_not_chatgpt_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    local = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    (tmp_path / "roaming/com.openai.chat").mkdir(parents=True)
    assert desktop.installed() is False
    _create_file(local / "Programs/ChatGPT/ChatGPT.exe")
    assert desktop.installed() is True
