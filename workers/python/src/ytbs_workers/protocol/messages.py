"""Typed JSON Lines IPC protocol models shared by Desktop UI and Python Workers."""

from __future__ import annotations

import json
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

PROTOCOL_VERSION = "1.0"


class IpcError(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class IpcRequest(BaseModel):
    id: str = Field(default_factory=lambda: f"req-{uuid.uuid4().hex[:12]}")
    version: str = PROTOCOL_VERSION
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)

    def to_json_line(self) -> str:
        return self.model_dump_json()


class IpcResponse(BaseModel):
    kind: Literal["response"] = "response"
    id: str
    version: str = PROTOCOL_VERSION
    status: Literal["success", "error"]
    result: Any = None
    error: IpcError | None = None


class IpcEvent(BaseModel):
    kind: Literal["event"] = "event"
    version: str = PROTOCOL_VERSION
    event: str
    timestamp: str
    payload: dict[str, Any] = Field(default_factory=dict)


class IpcProtocolError(Exception):
    """Raised when an inbound IPC line cannot be parsed into a valid envelope."""


def parse_ipc_line(raw_line: str) -> IpcResponse | IpcEvent:
    """Safely parse a single JSON line from Rust Core into an IpcResponse or IpcEvent."""
    try:
        data = json.loads(raw_line)
    except json.JSONDecodeError as exc:
        raise IpcProtocolError(f"Invalid JSON from core: {exc}") from exc

    if not isinstance(data, dict):
        raise IpcProtocolError("IPC message must be a JSON object")

    kind = data.get("kind")
    try:
        if kind == "event" or ("event" in data and "status" not in data):
            return IpcEvent.model_validate(data)
        return IpcResponse.model_validate(data)
    except ValidationError as exc:
        raise IpcProtocolError(f"IPC schema validation failed: {exc}") from exc
