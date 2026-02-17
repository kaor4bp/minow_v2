from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field

from minow.core.event_log.common import new_id, utc_now_iso
from minow.core.event_log.models import EventLogContextNode, EventLogEntry, EventLogLevel
from minow.core.schemas.types import JsonValue


@dataclass(slots=True)
class _MutableContext:
    context_id: str
    parent_context_id: str | None
    root_context_id: str
    kind: str
    name: str | None
    created_at_utc: str
    metadata: dict[str, JsonValue] = field(default_factory=dict)
    event_ids: list[str] = field(default_factory=list)
    child_ids: list[str] = field(default_factory=list)


class InMemoryEventLog:
    def __init__(
        self,
        *,
        max_traces: int = 2_000,
        max_events_per_context: int = 200,
    ) -> None:
        if max_traces <= 0:
            raise ValueError('max_traces must be > 0')
        if max_events_per_context <= 0:
            raise ValueError('max_events_per_context must be > 0')

        self._max_traces = max_traces
        self._max_events_per_context = max_events_per_context

        self._contexts: dict[str, _MutableContext] = {}
        self._events: dict[str, EventLogEntry] = {}
        self._trace_order: deque[str] = deque()
        self._lock = asyncio.Lock()

    async def create_root_context(
        self,
        *,
        context_id: str | None = None,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str:
        if not kind:
            raise ValueError('kind must not be empty')

        async with self._lock:
            root_id = context_id or new_id()
            now = utc_now_iso()
            node = _MutableContext(
                context_id=root_id,
                parent_context_id=None,
                root_context_id=root_id,
                kind=kind,
                name=name,
                created_at_utc=now,
                metadata=dict(metadata or {}),
            )
            self._contexts[root_id] = node
            self._trace_order.append(root_id)
            self._trim_locked()
            return root_id

    async def create_child_context(
        self,
        *,
        context_id: str | None = None,
        parent_context_id: str,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str:
        if not parent_context_id:
            raise ValueError('parent_context_id must not be empty')
        if not kind:
            raise ValueError('kind must not be empty')

        async with self._lock:
            parent = self._contexts.get(parent_context_id)
            if parent is None:
                raise KeyError(f'parent context not found: {parent_context_id}')

            child_id = context_id or new_id()
            child = _MutableContext(
                context_id=child_id,
                parent_context_id=parent_context_id,
                root_context_id=parent.root_context_id,
                kind=kind,
                name=name,
                created_at_utc=utc_now_iso(),
                metadata=dict(metadata or {}),
            )
            self._contexts[child_id] = child
            parent.child_ids.append(child_id)
            return child_id

    async def append(
        self,
        *,
        context_id: str,
        level: EventLogLevel,
        event: str,
        message: str | None = None,
        data: dict[str, JsonValue] | None = None,
    ) -> EventLogEntry:
        if not context_id:
            raise ValueError('context_id must not be empty')
        if not event:
            raise ValueError('event must not be empty')

        async with self._lock:
            context = self._contexts.get(context_id)
            if context is None:
                raise KeyError(f'context not found: {context_id}')

            entry = EventLogEntry(
                entry_id=new_id(),
                context_id=context.context_id,
                root_context_id=context.root_context_id,
                timestamp_utc=utc_now_iso(),
                level=level,
                event=event,
                message=message,
                data=dict(data or {}),
            )
            self._events[entry.entry_id] = entry
            context.event_ids.append(entry.entry_id)
            if len(context.event_ids) > self._max_events_per_context:
                dropped_id = context.event_ids.pop(0)
                self._events.pop(dropped_id, None)
            return entry

    async def get_subtree(self, *, context_id: str) -> EventLogContextNode | None:
        if not context_id:
            raise ValueError('context_id must not be empty')
        async with self._lock:
            if context_id not in self._contexts:
                return None
            return self._build_tree_locked(context_id)

    async def recent_traces(self, *, limit: int) -> list[EventLogContextNode]:
        if limit <= 0:
            return []
        async with self._lock:
            trace_ids = list(self._trace_order)[-limit:]
            return [self._build_tree_locked(trace_id) for trace_id in trace_ids if trace_id in self._contexts]

    async def close(self) -> None:
        return

    def _trim_locked(self) -> None:
        while len(self._trace_order) > self._max_traces:
            stale_root_id = self._trace_order.popleft()
            self._delete_subtree_locked(stale_root_id)

    def _delete_subtree_locked(self, context_id: str) -> None:
        context = self._contexts.pop(context_id, None)
        if context is None:
            return
        for child_id in list(context.child_ids):
            self._delete_subtree_locked(child_id)
        for entry_id in list(context.event_ids):
            self._events.pop(entry_id, None)

    def _build_tree_locked(self, context_id: str) -> EventLogContextNode:
        context = self._contexts[context_id]
        return EventLogContextNode(
            context_id=context.context_id,
            parent_context_id=context.parent_context_id,
            root_context_id=context.root_context_id,
            kind=context.kind,
            name=context.name,
            created_at_utc=context.created_at_utc,
            metadata=dict(context.metadata),
            events=[self._events[event_id] for event_id in context.event_ids if event_id in self._events],
            children=[
                self._build_tree_locked(child_id) for child_id in context.child_ids if child_id in self._contexts
            ],
        )
