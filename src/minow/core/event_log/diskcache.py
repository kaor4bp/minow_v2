from __future__ import annotations

import asyncio
from pathlib import Path

from minow.core.event_log.common import new_id, utc_now_iso
from minow.core.event_log.models import EventLogContextNode, EventLogEntry, EventLogLevel
from minow.core.schemas.types import JsonValue

try:
    from diskcache import Cache
except ModuleNotFoundError:  # pragma: no cover - optional dependency fallback
    Cache = None  # type: ignore[assignment]


class DiskCacheEventLog:
    _TRACE_SEQ_KEY = '__minow_event_log_trace_seq__'
    _CTX_KEY_PREFIX = 'eventlog:ctx:'
    _TRACE_KEY_PREFIX = 'eventlog:trace:'

    def __init__(
        self,
        directory: str,
        *,
        max_traces: int = 2_000,
        max_events_per_context: int = 200,
        reset_on_start: bool = True,
    ) -> None:
        if Cache is None:
            raise RuntimeError('diskcache is not installed; install dependency to use DiskCacheEventLog')
        if max_traces <= 0:
            raise ValueError('max_traces must be > 0')
        if max_events_per_context <= 0:
            raise ValueError('max_events_per_context must be > 0')

        Path(directory).mkdir(parents=True, exist_ok=True)
        self._cache = Cache(directory)
        self._max_traces = max_traces
        self._max_events_per_context = max_events_per_context
        if reset_on_start:
            self._cache.clear()

    async def create_root_context(
        self,
        *,
        context_id: str | None = None,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str:
        return await asyncio.to_thread(self._create_root_context_sync, context_id, kind, name, metadata or {})

    async def create_child_context(
        self,
        *,
        context_id: str | None = None,
        parent_context_id: str,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str:
        return await asyncio.to_thread(
            self._create_child_context_sync,
            context_id,
            parent_context_id,
            kind,
            name,
            metadata or {},
        )

    async def append(
        self,
        *,
        context_id: str,
        level: EventLogLevel,
        event: str,
        message: str | None = None,
        data: dict[str, JsonValue] | None = None,
    ) -> EventLogEntry:
        return await asyncio.to_thread(
            self._append_sync,
            context_id,
            level,
            event,
            message,
            data or {},
        )

    async def get_subtree(self, *, context_id: str) -> EventLogContextNode | None:
        return await asyncio.to_thread(self._get_subtree_sync, context_id)

    async def recent_traces(self, *, limit: int) -> list[EventLogContextNode]:
        if limit <= 0:
            return []
        return await asyncio.to_thread(self._recent_traces_sync, limit)

    async def close(self) -> None:
        await asyncio.to_thread(self._cache.close)

    def _create_root_context_sync(
        self,
        context_id: str | None,
        kind: str,
        name: str | None,
        metadata: dict[str, JsonValue],
    ) -> str:
        if not kind:
            raise ValueError('kind must not be empty')
        with self._cache.transact():
            root_id = context_id or new_id()
            now = utc_now_iso()
            trace_seq = int(self._cache.get(self._TRACE_SEQ_KEY, default=0)) + 1
            self._cache.set(self._TRACE_SEQ_KEY, trace_seq)
            self._cache.set(
                self._context_key(root_id),
                {
                    'context_id': root_id,
                    'parent_context_id': None,
                    'root_context_id': root_id,
                    'kind': kind,
                    'name': name,
                    'created_at_utc': now,
                    'metadata': dict(metadata),
                    'events': [],
                    'children': [],
                },
            )
            self._cache.set(self._trace_key(trace_seq), root_id)

            stale_seq = trace_seq - self._max_traces
            if stale_seq > 0:
                stale_root = self._cache.get(self._trace_key(stale_seq), default=None)
                self._cache.delete(self._trace_key(stale_seq))
                if isinstance(stale_root, str):
                    self._delete_subtree_sync(stale_root)
            return root_id

    def _create_child_context_sync(
        self,
        context_id: str | None,
        parent_context_id: str,
        kind: str,
        name: str | None,
        metadata: dict[str, JsonValue],
    ) -> str:
        if not parent_context_id:
            raise ValueError('parent_context_id must not be empty')
        if not kind:
            raise ValueError('kind must not be empty')
        with self._cache.transact():
            parent = self._cache.get(self._context_key(parent_context_id), default=None)
            if not isinstance(parent, dict):
                raise KeyError(f'parent context not found: {parent_context_id}')
            child_id = context_id or new_id()
            child = {
                'context_id': child_id,
                'parent_context_id': parent_context_id,
                'root_context_id': str(parent['root_context_id']),
                'kind': kind,
                'name': name,
                'created_at_utc': utc_now_iso(),
                'metadata': dict(metadata),
                'events': [],
                'children': [],
            }
            parent_children = list(parent.get('children', []))
            parent_children.append(child_id)
            parent['children'] = parent_children
            self._cache.set(self._context_key(parent_context_id), parent)
            self._cache.set(self._context_key(child_id), child)
            return child_id

    def _append_sync(
        self,
        context_id: str,
        level: EventLogLevel,
        event: str,
        message: str | None,
        data: dict[str, JsonValue],
    ) -> EventLogEntry:
        if not context_id:
            raise ValueError('context_id must not be empty')
        if not event:
            raise ValueError('event must not be empty')

        with self._cache.transact():
            payload = self._cache.get(self._context_key(context_id), default=None)
            if not isinstance(payload, dict):
                raise KeyError(f'context not found: {context_id}')
            entry = EventLogEntry(
                entry_id=new_id(),
                context_id=str(payload['context_id']),
                root_context_id=str(payload['root_context_id']),
                timestamp_utc=utc_now_iso(),
                level=level,
                event=event,
                message=message,
                data=dict(data),
            )
            events = list(payload.get('events', []))
            events.append(entry.to_dict())
            if len(events) > self._max_events_per_context:
                events = events[-self._max_events_per_context :]
            payload['events'] = events
            self._cache.set(self._context_key(context_id), payload)
            return entry

    def _get_subtree_sync(self, context_id: str) -> EventLogContextNode | None:
        if not context_id:
            raise ValueError('context_id must not be empty')
        payload = self._cache.get(self._context_key(context_id), default=None)
        if not isinstance(payload, dict):
            return None
        return self._context_from_payload(payload)

    def _recent_traces_sync(self, limit: int) -> list[EventLogContextNode]:
        trace_seq = int(self._cache.get(self._TRACE_SEQ_KEY, default=0))
        if trace_seq <= 0:
            return []
        start = max(1, trace_seq - limit + 1)
        out: list[EventLogContextNode] = []
        for seq in range(start, trace_seq + 1):
            root_id = self._cache.get(self._trace_key(seq), default=None)
            if not isinstance(root_id, str):
                continue
            payload = self._cache.get(self._context_key(root_id), default=None)
            if not isinstance(payload, dict):
                continue
            out.append(self._context_from_payload(payload))
        return out

    def _context_from_payload(self, payload: dict[str, object]) -> EventLogContextNode:
        children: list[EventLogContextNode] = []
        for child_id in payload.get('children', []):  # type: ignore[assignment]
            if not isinstance(child_id, str):
                continue
            child_payload = self._cache.get(self._context_key(child_id), default=None)
            if isinstance(child_payload, dict):
                children.append(self._context_from_payload(child_payload))

        events: list[EventLogEntry] = []
        for raw in payload.get('events', []):  # type: ignore[assignment]
            if not isinstance(raw, dict):
                continue
            level_raw = str(raw.get('level', 'INFO')).upper()
            level = EventLogLevel(level_raw) if level_raw in EventLogLevel.__members__ else EventLogLevel.INFO
            events.append(
                EventLogEntry(
                    entry_id=str(raw.get('entry_id', '')),
                    context_id=str(raw.get('context_id', payload['context_id'])),
                    root_context_id=str(raw.get('root_context_id', payload['root_context_id'])),
                    timestamp_utc=str(raw.get('timestamp_utc', payload['created_at_utc'])),
                    level=level,
                    event=str(raw.get('event', '')),
                    message=str(raw.get('message')) if raw.get('message') is not None else None,
                    data=dict(raw.get('data', {})) if isinstance(raw.get('data'), dict) else {},
                )
            )

        return EventLogContextNode(
            context_id=str(payload['context_id']),
            parent_context_id=str(payload.get('parent_context_id'))
            if payload.get('parent_context_id') is not None
            else None,
            root_context_id=str(payload['root_context_id']),
            kind=str(payload['kind']),
            name=str(payload['name']) if payload.get('name') is not None else None,
            created_at_utc=str(payload['created_at_utc']),
            metadata=dict(payload.get('metadata', {})) if isinstance(payload.get('metadata'), dict) else {},
            events=events,
            children=children,
        )

    def _delete_subtree_sync(self, context_id: str) -> None:
        payload = self._cache.get(self._context_key(context_id), default=None)
        if not isinstance(payload, dict):
            return
        for child_id in payload.get('children', []):
            if isinstance(child_id, str):
                self._delete_subtree_sync(child_id)
        self._cache.delete(self._context_key(context_id))

    @classmethod
    def _context_key(cls, context_id: str) -> str:
        return f'{cls._CTX_KEY_PREFIX}{context_id}'

    @classmethod
    def _trace_key(cls, seq: int) -> str:
        return f'{cls._TRACE_KEY_PREFIX}{seq:020d}'
