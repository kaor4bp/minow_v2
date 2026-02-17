from __future__ import annotations

from typing import Protocol

from minow.core.event_log.models import EventLogContextNode, EventLogEntry, EventLogLevel
from minow.core.schemas.types import JsonValue


class EventLog(Protocol):
    async def create_root_context(
        self,
        *,
        context_id: str | None = None,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str: ...

    async def create_child_context(
        self,
        *,
        context_id: str | None = None,
        parent_context_id: str,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str: ...

    async def append(
        self,
        *,
        context_id: str,
        level: EventLogLevel,
        event: str,
        message: str | None = None,
        data: dict[str, JsonValue] | None = None,
    ) -> EventLogEntry: ...

    async def get_subtree(self, *, context_id: str) -> EventLogContextNode | None: ...

    async def recent_traces(self, *, limit: int) -> list[EventLogContextNode]: ...

    async def close(self) -> None: ...
