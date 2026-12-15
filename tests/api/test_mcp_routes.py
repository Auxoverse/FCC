"""FCC's MCP endpoint speaks JSON-RPC and only serves while enabled."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from fastapi.responses import JSONResponse

from free_claude_code.api import mcp_routes
from free_claude_code.api.mcp_routes import _dispatch, _respond
from free_claude_code.application.code_sessions.models import (
    CodeDetail,
    CodeItem,
    CodeRun,
    CodeSession,
)
from free_claude_code.application.model_catalog import CatalogModel, ModelCatalog


def message(method: str, params: Any = None, identifier: Any = 1) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": identifier,
        "method": method,
        "params": params,
    }


class _Lease:
    def __init__(self) -> None:
        self.released = False
        self.settings = SimpleNamespace(model="probe/model")
        self.generation_id = 1
        self.model_info = None

    async def wait_for_token_estimation(self) -> None:
        return None

    async def release(self) -> None:
        self.released = True


class _Requests:
    def __init__(self, lease: _Lease) -> None:
        self._lease = lease

    async def acquire(self) -> _Lease:
        return self._lease


class _Handler:
    captured: ClassVar[dict[str, Any]] = {}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def create(self, request_data: Any, *, request_id: str) -> JSONResponse:
        _Handler.captured = {"model": request_data.model, "request_id": request_id}
        return JSONResponse({"choices": [{"message": {"content": "hello there"}}]})


class _Code:
    def __init__(self, detail: CodeDetail) -> None:
        self._detail = detail
        self.sent: dict[str, Any] = {}

    def availability(self) -> tuple[bool, str | None]:
        return True, None

    async def create_session(self, session_id: str, cwd: str) -> CodeSession:
        return CodeSession(id=session_id, cwd=cwd, model="probe/model")

    async def get_detail(self, session_id: str) -> CodeDetail:
        return self._detail

    async def send(
        self,
        session_id: str,
        operation_id: str,
        revision: int,
        text: str,
        *,
        expected_epoch: str,
    ) -> CodeRun:
        self.sent = {
            "session_id": session_id,
            "operation_id": operation_id,
            "revision": revision,
            "text": text,
            "expected_epoch": expected_epoch,
        }
        return CodeRun(
            id="run-2", session_id=session_id, text=text, model="probe/model"
        )


def detail() -> CodeDetail:
    session = CodeSession(id="s-1", cwd="/tmp", model="probe/model", revision=7)
    run = CodeRun(id="run-1", session_id="s-1", text="hi", model="probe/model")
    items = (
        CodeItem(
            id="i-1",
            session_id="s-1",
            sequence=1,
            run_id="run-1",
            kind="assistant_message",
            text="an earlier answer",
        ),
    )
    return CodeDetail(
        session=session,
        run=run,
        items=items,
        prompts=(),
        epoch="epoch-1",
        version=3,
        cursor=0,
    )


def services(**kwargs: Any) -> SimpleNamespace:
    return SimpleNamespace(**kwargs)


@pytest.mark.asyncio
async def test_initialize_advertises_tools() -> None:
    result = await _dispatch(message("initialize"), None, "req-1")
    assert result is not None
    assert result["result"]["protocolVersion"] == mcp_routes._PROTOCOL_VERSION
    assert result["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert result["result"]["serverInfo"]["name"] == "Free Claude Code"


@pytest.mark.asyncio
async def test_tools_list_offers_the_five_prefixed_tools() -> None:
    result = await _dispatch(message("tools/list"), None, "req-1")
    assert result is not None
    names = [tool["name"] for tool in result["result"]["tools"]]
    assert names == [
        "fcc_chat",
        "fcc_list_models",
        "fcc_session_create",
        "fcc_session_send",
        "fcc_session_status",
    ]
    assert all(name.startswith("fcc_") for name in names)


@pytest.mark.asyncio
async def test_notifications_are_accepted_without_a_reply() -> None:
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert await _dispatch(notification, None, "req-1") is None


@pytest.mark.asyncio
async def test_unknown_method_is_a_protocol_error() -> None:
    result = await _dispatch(message("resources/list"), None, "req-1")
    assert result is not None
    assert result["error"]["code"] == -32601


@pytest.mark.asyncio
async def test_wrong_jsonrpc_version_is_rejected() -> None:
    result = await _respond({"jsonrpc": "1.0", "method": "ping"}, None, "req-1")
    assert result is not None
    assert result["error"]["code"] == -32600


@pytest.mark.asyncio
async def test_unknown_tool_is_invalid_params() -> None:
    result = await _dispatch(
        message("tools/call", {"name": "other_tool", "arguments": {}}),
        None,
        "req-1",
    )
    assert result is not None
    assert result["error"]["code"] == -32602


@pytest.mark.asyncio
async def test_chat_returns_the_model_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lease = _Lease()
    monkeypatch.setattr(mcp_routes, "ChatHandler", _Handler)
    result = await _dispatch(
        message("tools/call", {"name": "fcc_chat", "arguments": {"prompt": "hi"}}),
        services(requests=_Requests(lease)),
        "req-9",
    )
    assert result is not None
    payload = json.loads(result["result"]["content"][0]["text"])
    assert payload == {"model": "probe/model", "text": "hello there"}
    assert _Handler.captured["model"] == "probe/model"
    assert _Handler.captured["request_id"] == "req-9"
    assert lease.released is True


@pytest.mark.asyncio
async def test_chat_reports_upstream_failures_as_tool_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Failing(_Handler):
        async def create(self, request_data: Any, *, request_id: str) -> JSONResponse:
            return JSONResponse({"detail": "no quota"}, status_code=429)

    lease = _Lease()
    monkeypatch.setattr(mcp_routes, "ChatHandler", _Failing)
    result = await _dispatch(
        message("tools/call", {"name": "fcc_chat", "arguments": {"prompt": "hi"}}),
        services(requests=_Requests(lease)),
        "req-1",
    )
    assert result is not None
    assert result["result"]["isError"] is True
    assert "no quota" in result["result"]["content"][0]["text"]
    assert lease.released is True


@pytest.mark.asyncio
async def test_chat_requires_a_prompt() -> None:
    result = await _dispatch(
        message("tools/call", {"name": "fcc_chat", "arguments": {}}),
        None,
        "req-1",
    )
    assert result is not None
    assert result["result"]["isError"] is True
    assert "'prompt' is required" in result["result"]["content"][0]["text"]


@pytest.mark.asyncio
async def test_list_models_reports_the_catalog_and_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    catalog = ModelCatalog(
        (CatalogModel("probe/model", "probe/model", "Probe Model", True),),
        "probe/model",
    )
    snapshot_holder = SimpleNamespace(catalog_snapshot=lambda: object())
    monkeypatch.setattr(mcp_routes, "read_model_catalog", lambda snapshot: catalog)
    result = await _dispatch(
        message("tools/call", {"name": "fcc_list_models", "arguments": {}}),
        services(requests=snapshot_holder),
        "req-1",
    )
    assert result is not None
    payload = json.loads(result["result"]["content"][0]["text"])
    assert payload["default_model_id"] == "probe/model"
    assert payload["models"] == [
        {
            "id": "probe/model",
            "display_name": "Probe Model",
            "provider_model_ref": "probe/model",
            "context_window_tokens": None,
            "max_output_tokens": None,
            "supports_reasoning": True,
        }
    ]


@pytest.mark.asyncio
async def test_session_create_returns_the_new_session() -> None:
    code = _Code(detail())
    result = await _dispatch(
        message("tools/call", {"name": "fcc_session_create", "arguments": {}}),
        services(code=code),
        "req-1",
    )
    assert result is not None
    payload = json.loads(result["result"]["content"][0]["text"])
    assert payload["model"] == "probe/model"
    assert payload["status"] == "ready"
    assert Path(payload["cwd"]).is_dir()


@pytest.mark.asyncio
async def test_session_create_rejects_a_missing_directory() -> None:
    code = _Code(detail())
    result = await _dispatch(
        message(
            "tools/call",
            {"name": "fcc_session_create", "arguments": {"cwd": "/no/such/dir"}},
        ),
        services(code=code),
        "req-1",
    )
    assert result is not None
    assert result["result"]["isError"] is True
    assert "not a directory" in result["result"]["content"][0]["text"]


@pytest.mark.asyncio
async def test_session_send_uses_the_session_revision_and_epoch() -> None:
    code = _Code(detail())
    result = await _dispatch(
        message(
            "tools/call",
            {
                "name": "fcc_session_send",
                "arguments": {"session_id": "s-1", "message": "do it"},
            },
        ),
        services(code=code),
        "req-1",
    )
    assert result is not None
    payload = json.loads(result["result"]["content"][0]["text"])
    assert payload == {
        "session_id": "s-1",
        "run_id": "run-2",
        "status": "preparing",
        "submission_started": False,
    }
    assert code.sent["revision"] == 7
    assert code.sent["expected_epoch"] == "epoch-1"
    assert code.sent["text"] == "do it"


@pytest.mark.asyncio
async def test_session_status_reports_state_and_recent_items() -> None:
    code = _Code(detail())
    result = await _dispatch(
        message(
            "tools/call",
            {"name": "fcc_session_status", "arguments": {"session_id": "s-1"}},
        ),
        services(code=code),
        "req-1",
    )
    assert result is not None
    payload = json.loads(result["result"]["content"][0]["text"])
    assert payload["session"]["revision"] == 7
    assert payload["run"]["id"] == "run-1"
    assert payload["items"] == [
        {
            "kind": "assistant_message",
            "title": "",
            "text": "an earlier answer",
            "complete": False,
        }
    ]


@pytest.mark.asyncio
async def test_session_tools_need_code_support() -> None:
    result = await _dispatch(
        message(
            "tools/call",
            {"name": "fcc_session_status", "arguments": {"session_id": "s-1"}},
        ),
        services(code=None),
        "req-1",
    )
    assert result is not None
    assert result["result"]["isError"] is True
    assert "unavailable" in result["result"]["content"][0]["text"]
