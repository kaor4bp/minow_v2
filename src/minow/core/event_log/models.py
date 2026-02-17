from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from minow.core.schemas.types import JsonValue


class EventLogLevel(StrEnum):
    DEBUG = 'DEBUG'
    INFO = 'INFO'
    WARNING = 'WARNING'
    ERROR = 'ERROR'


@dataclass(slots=True, frozen=True)
class EventLogEntry:
    entry_id: str
    context_id: str
    root_context_id: str
    timestamp_utc: str
    level: EventLogLevel
    event: str
    message: str | None = None
    data: dict[str, JsonValue] = field(default_factory=dict)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            'entry_id': self.entry_id,
            'context_id': self.context_id,
            'root_context_id': self.root_context_id,
            'timestamp_utc': self.timestamp_utc,
            'level': self.level.value,
            'event': self.event,
            'message': self.message,
            'data': dict(self.data),
        }


@dataclass(slots=True, frozen=True)
class EventLogContextNode:
    context_id: str
    parent_context_id: str | None
    root_context_id: str
    kind: str
    name: str | None
    created_at_utc: str
    metadata: dict[str, JsonValue] = field(default_factory=dict)
    events: list[EventLogEntry] = field(default_factory=list)
    children: list['EventLogContextNode'] = field(default_factory=list)

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            'context_id': self.context_id,
            'parent_context_id': self.parent_context_id,
            'root_context_id': self.root_context_id,
            'kind': self.kind,
            'name': self.name,
            'created_at_utc': self.created_at_utc,
            'metadata': dict(self.metadata),
            'events': [item.to_dict() for item in self.events],
            'children': [item.to_dict() for item in self.children],
        }
