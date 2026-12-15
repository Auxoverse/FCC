"""Model Context Protocol endpoint backing the ChatGPT Desktop integration.

The ChatGPT desktop app can only reach Free Claude Code through an MCP
plugin, so this endpoint exposes chat, model listing, and coding-session
tools over streamable HTTP JSON-RPC. It stays disabled until the user
connects the integration in the Admin UI; the enable flag lives in FCC's
own state, because the client keeps no local configuration to write.
"""

import os
from pathlib import Path
from uuid import uuid4

import simplejson
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from loguru import logger

from free_claude_code.api.request_ids import get_request_id
from free_claude_code.application.code_sessions import CodeApplicationPort
from free_claude_code.application.model_catalog import read_model_catalog
from free_claude_code.application.ports import (
    ProviderResolver,
    RequestRuntimeLease,
)
from free_claude_code.config.paths import chatgpt_desktop_endpoint_path
from free_claude_code.core.chat_completions.request import ChatRequest
from free_claude_code.core.json_types import JsonObject, JsonValue, load_json_value
from free_claude_code.core.trace import trace_event
from free_claude_code.core.version import package_version
from free_claude_code.harnesses import chatgpt_desktop_integration

from .dependencies import get_services, require_proxy_auth, resolve_provider
from .handlers.chat import ChatHandler
from .ports import ApiServices

router = APIRouter()

_PROTOCOL_VERSION = "2025-06-18"
_MAX_LISTED_ITEMS = 20
_TEXT_LIMIT = 4_000

_TOOL_DEFINITIONS: tuple[JsonObject, ...] = (
    {
        "name": "fcc_chat",
        "description": (
            "Send a prompt to the model Free Claude Code currently routes to"
            " and return its reply. Use this to reach FCC's configured provider"
            " models from inside ChatGPT."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "The prompt to send to the selected model.",
                },
                "model": {
                    "type": "string",
                    "description": (
                        "Optional FCC model id from fcc_list_models. Defaults"
                        " to the model selected in FCC."
                    ),
                },
            },
            "required": ["prompt"],
            "additionalProperties": False,
        },
    },
    {
        "name": "fcc_list_models",
        "description": (
            "List the models Free Claude Code can route to, with the current"
            " default, so a caller can pick one for fcc_chat."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "fcc_session_create",
        "description": (
            "Start an FCC coding session in a working directory and return its"
            " session id."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cwd": {
                    "type": "string",
                    "description": (
                        "Absolute working directory for the session. Defaults"
                        " to the FCC server's directory."
                    ),
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "fcc_session_send",
        "description": (
            "Send a message to an existing FCC coding session and return the"
            " queued run. Poll fcc_session_status for the reply."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "message": {"type": "string"},
            },
            "required": ["session_id", "message"],
            "additionalProperties": False,
        },
    },
    {
        "name": "fcc_session_status",
        "description": (
            "Read an FCC coding session: its state, the active run, and recent items."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"session_id": {"type": "string"}},
            "required": ["session_id"],
            "additionalProperties": False,
        },
    },
)

_TOOL_NAMES = frozenset(tool["name"] for tool in _TOOL_DEFINITIONS)


def _provider_resolver(lease: RequestRuntimeLease) -> ProviderResolver:
    return lambda provider_type, api_key_number: resolve_provider(
        provider_type, api_key_number, lease=lease
    )


def _text_result(payload: JsonObject) -> JsonObject:
    return {
        "content": [
            {"type": "text", "text": simplejson.dumps(payload, ensure_ascii=False)}
        ]
    }


def _error_result(message: str) -> JsonObject:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _rpc_result(identifier: JsonValue, result: JsonObject) -> JsonObject:
    return {"jsonrpc": "2.0", "id": identifier, "result": result}


def _rpc_error(identifier: JsonValue, code: int, message: str) -> JsonObject:
    return {
        "jsonrpc": "2.0",
        "id": identifier,
        "error": {"code": code, "message": message},
    }


def _string_arg(
    arguments: JsonObject, key: str, *, required: bool = True
) -> str | None:
    value = arguments.get(key)
    if value is None:
        if required:
            raise ValueError(f"'{key}' is required")
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"'{key}' must be a non-empty string")
    return value


def _code_service(services: ApiServices) -> CodeApplicationPort:
    code = services.code
    if code is None:
        raise ValueError("Coding sessions are unavailable on this FCC install.")
    return code


def _detail_text(body: bytes) -> str:
    try:
        document = load_json_value(body)
    except ValueError:
        return "The request failed."
    if isinstance(document, dict):
        detail = document.get("detail")
        if isinstance(detail, str):
            return detail
    return "The request failed."


def _chat_text(body: bytes) -> str:
    document = load_json_value(body)
    if not isinstance(document, dict):
        return ""
    choices = document.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            text = part.get("text") if isinstance(part, dict) else None
            if isinstance(text, str):
                parts.append(text)
        content = "".join(parts)
    return content if isinstance(content, str) else ""


async def _fcc_chat(
    arguments: JsonObject, services: ApiServices, request_id: str
) -> JsonObject:
    prompt = _string_arg(arguments, "prompt") or ""
    model = _string_arg(arguments, "model", required=False)
    lease = await services.requests.acquire()
    try:
        await lease.wait_for_token_estimation()
        handler = ChatHandler(
            lease.settings,
            _provider_resolver(lease),
            generation_id=lease.generation_id,
            request_headers={},
            model_info_lookup=lease.model_info,
        )
        resolved_model = model or lease.settings.model
        request_data = ChatRequest(
            model=resolved_model,
            messages=[{"role": "user", "content": prompt}],
        )
        response = await handler.create(request_data, request_id=request_id)
    finally:
        await lease.release()
    if response.status_code != 200:
        return _error_result(_detail_text(bytes(response.body)))
    return _text_result(
        {"model": resolved_model, "text": _chat_text(bytes(response.body))}
    )


def _fcc_list_models(services: ApiServices) -> JsonObject:
    catalog = read_model_catalog(services.requests.catalog_snapshot())
    models = [
        {
            "id": model.wire_slug,
            "display_name": model.display_name,
            "provider_model_ref": model.provider_model_ref,
            "context_window_tokens": model.context_window_tokens,
            "max_output_tokens": model.max_output_tokens,
            "supports_reasoning": model.supports_reasoning,
        }
        for model in catalog.models
    ]
    return _text_result(
        {"default_model_id": catalog.default_model_id, "models": models}
    )


async def _fcc_session_create(
    arguments: JsonObject, services: ApiServices
) -> JsonObject:
    cwd = _string_arg(arguments, "cwd", required=False) or os.getcwd()
    if not Path(cwd).is_dir():
        raise ValueError(f"'cwd' is not a directory: {cwd}")
    code = _code_service(services)
    available, reason = code.availability()
    if not available:
        raise ValueError(reason or "Coding sessions are unavailable.")
    session = await code.create_session(str(uuid4()), cwd)
    return _text_result(
        {
            "session_id": session.id,
            "cwd": session.cwd,
            "model": session.model,
            "status": session.status,
        }
    )


async def _fcc_session_send(arguments: JsonObject, services: ApiServices) -> JsonObject:
    session_id = _string_arg(arguments, "session_id") or ""
    message = _string_arg(arguments, "message") or ""
    code = _code_service(services)
    detail = await code.get_detail(session_id)
    run = await code.send(
        session_id,
        str(uuid4()),
        detail.session.revision,
        message,
        expected_epoch=detail.epoch,
    )
    return _text_result(
        {
            "session_id": session_id,
            "run_id": run.id,
            "status": run.status,
            "submission_started": run.submission_started,
        }
    )


async def _fcc_session_status(
    arguments: JsonObject, services: ApiServices
) -> JsonObject:
    session_id = _string_arg(arguments, "session_id") or ""
    code = _code_service(services)
    detail = await code.get_detail(session_id)
    items = [
        {
            "kind": item.kind,
            "title": item.title,
            "text": item.text[:_TEXT_LIMIT],
            "complete": item.complete,
        }
        for item in detail.items[-_MAX_LISTED_ITEMS:]
        if item.text or item.title
    ]
    run = detail.run
    return _text_result(
        {
            "session": {
                "id": detail.session.id,
                "title": detail.session.title,
                "model": detail.session.model,
                "mode": detail.session.mode,
                "revision": detail.session.revision,
                "status": detail.session.status,
                "error": detail.session.error,
            },
            "run": (
                None
                if run is None
                else {"id": run.id, "status": run.status, "error": run.error}
            ),
            "items": items,
            "active_prompt_ids": list(detail.active_prompt_ids),
            "active_review_ids": list(detail.active_review_ids),
        }
    )


async def _call_tool(
    name: str, arguments: JsonObject, services: ApiServices, request_id: str
) -> JsonObject:
    try:
        if name == "fcc_chat":
            return await _fcc_chat(arguments, services, request_id)
        if name == "fcc_list_models":
            return _fcc_list_models(services)
        if name == "fcc_session_create":
            return await _fcc_session_create(arguments, services)
        if name == "fcc_session_send":
            return await _fcc_session_send(arguments, services)
        return await _fcc_session_status(arguments, services)
    except ValueError as error:
        return _error_result(str(error))


async def _dispatch(
    message: JsonObject, services: ApiServices, request_id: str
) -> JsonObject | None:
    method = message.get("method")
    if not isinstance(method, str):
        return _rpc_error(message.get("id"), -32600, "Invalid Request")
    if method.startswith("notifications/"):
        return None
    params = message.get("params") or {}
    if not isinstance(params, dict):
        return _rpc_error(message.get("id"), -32602, "Invalid params")
    if method == "initialize":
        return _rpc_result(
            message.get("id"),
            {
                "protocolVersion": _PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": "Free Claude Code",
                    "version": package_version(),
                },
            },
        )
    if method == "ping":
        return _rpc_result(message.get("id"), {})
    if method == "tools/list":
        return _rpc_result(
            message.get("id"), {"tools": [dict(tool) for tool in _TOOL_DEFINITIONS]}
        )
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if name not in _TOOL_NAMES or not isinstance(arguments, dict):
            return _rpc_error(message.get("id"), -32602, f"Unknown tool: {name}")
        trace_event(
            stage="ingress",
            event="free_claude_code.api.mcp.tools_call",
            source="api",
            tool=str(name),
        )
        result = await _call_tool(str(name), arguments, services, request_id)
        return _rpc_result(message.get("id"), result)
    return _rpc_error(message.get("id"), -32601, f"Method not found: {method}")


async def _respond(
    message: JsonObject, services: ApiServices, request_id: str
) -> JsonObject | None:
    if message.get("jsonrpc") != "2.0":
        return _rpc_error(message.get("id"), -32600, "Invalid Request")
    try:
        return await _dispatch(message, services, request_id)
    except ValueError as error:
        return _rpc_error(message.get("id"), -32603, str(error))
    except Exception as error:
        logger.warning(
            "MCP request failed: method={} exc_type={}",
            message.get("method"),
            type(error).__name__,
        )
        return _rpc_error(message.get("id"), -32603, "Internal error")


@router.post("/mcp")
async def mcp_endpoint(
    request: Request,
    services: ApiServices = Depends(get_services),
    _auth=Depends(require_proxy_auth),
) -> Response:
    """Serve MCP JSON-RPC requests while the ChatGPT Desktop card is on."""

    path = chatgpt_desktop_endpoint_path()
    try:
        enabled = chatgpt_desktop_integration.is_enabled(path)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    if not enabled:
        raise HTTPException(
            status_code=503,
            detail=(
                "The ChatGPT Desktop integration is disabled."
                " Enable it in Admin -> Integrations."
            ),
        )
    request_id = get_request_id(request)
    try:
        payload: JsonValue = load_json_value(await request.body())
    except ValueError:
        return JSONResponse(content=_rpc_error(None, -32700, "Parse error"))
    if isinstance(payload, list):
        responses: list[JsonObject] = []
        for item in payload:
            if not isinstance(item, dict):
                responses.append(_rpc_error(None, -32600, "Invalid Request"))
                continue
            response = await _respond(item, services, request_id)
            if response is not None:
                responses.append(response)
        return JSONResponse(content=responses)
    if isinstance(payload, dict):
        response = await _respond(payload, services, request_id)
        if response is None:
            return Response(status_code=202)
        return JSONResponse(content=response)
    return JSONResponse(content=_rpc_error(None, -32600, "Invalid Request"))
