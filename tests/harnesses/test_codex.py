"""Codex executable discovery and process environment setup."""

import os
from pathlib import Path

import pytest

from free_claude_code.harnesses import codex


def _write_executable(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)


def _no_codex(name: str) -> None:
    return None


@pytest.mark.skipif(os.name == "nt", reason="POSIX nvm layout")
def test_resolve_codex_binary_prefers_explicit_then_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "")
    assert codex.resolve_codex_binary("custom-codex") == "custom-codex"
    found = tmp_path / "bin/codex"

    def which(name: str) -> str:
        return str(found)

    monkeypatch.setattr(codex.shutil, "which", which)
    assert codex.resolve_codex_binary() == str(found)


@pytest.mark.skipif(os.name == "nt", reason="POSIX nvm layout")
def test_resolve_codex_binary_finds_newest_nvm_install_under_minimal_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    older = home / ".nvm/versions/node/v22.23.5/bin/codex"
    newer = home / ".nvm/versions/node/v26.7.0/bin/codex"
    _write_executable(older)
    _write_executable(newer)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(codex.shutil, "which", _no_codex)
    monkeypatch.setattr(codex, "_SYSTEM_CODEX_PATHS", ())
    monkeypatch.delenv("NVM_DIR", raising=False)
    assert codex.resolve_codex_binary() == str(newer)


@pytest.mark.skipif(os.name == "nt", reason="POSIX nvm layout")
def test_resolve_codex_binary_honors_nvm_dir_and_skips_missing_installs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    nvm_root = tmp_path / "custom-nvm"
    binary = nvm_root / "versions/node/v24.1.0/bin/codex"
    _write_executable(binary)
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(codex.shutil, "which", _no_codex)
    monkeypatch.setattr(codex, "_SYSTEM_CODEX_PATHS", ())
    monkeypatch.setenv("NVM_DIR", str(nvm_root))
    assert codex.resolve_codex_binary() == str(binary)


@pytest.mark.skipif(os.name == "nt", reason="POSIX nvm layout")
def test_resolve_codex_binary_returns_none_when_no_install_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(codex.shutil, "which", _no_codex)
    monkeypatch.setattr(codex, "_SYSTEM_CODEX_PATHS", ())
    monkeypatch.delenv("NVM_DIR", raising=False)
    assert codex.resolve_codex_binary() is None


def test_codex_process_environment_prepends_binary_and_fcc_command_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    binary = tmp_path / "nvm/bin/codex"
    fcc_bin = tmp_path / "fcc/bin"
    monkeypatch.setattr(codex.sys, "executable", str(fcc_bin / "python"))
    base = {"PATH": os.pathsep.join(("/usr/bin", "/bin")), "KEEP": "yes"}
    before = dict(base)
    env = codex.codex_process_environment(str(binary), base)
    assert env["PATH"] == os.pathsep.join(
        (str(binary.parent), str(fcc_bin), "/usr/bin", "/bin")
    )
    assert env["KEEP"] == "yes"
    assert base == before


def test_relative_codex_command_does_not_invent_path_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = {"PATH": "/usr/bin"}
    assert codex.codex_process_environment("codex", base) == base
