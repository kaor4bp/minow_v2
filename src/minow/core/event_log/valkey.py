from __future__ import annotations

import json

from minow.core.event_log.common import new_id, utc_now_iso
from minow.core.event_log.models import EventLogContextNode, EventLogEntry, EventLogLevel
from minow.core.schemas.types import JsonValue

try:
    import redis.asyncio as redis_async
except ModuleNotFoundError:  # pragma: no cover - optional dependency fallback
    redis_async = None  # type: ignore[assignment]


class ValkeyEventLog:
    def __init__(
        self,
        *,
        host: str = '127.0.0.1',
        port: int = 6379,
        db: int = 0,
        password: str | None = None,
        namespace: str = 'minow:event-log',
        max_traces: int = 2_000,
        max_events_per_context: int = 200,
        context_ttl_seconds: int | None = 3_600,
        context_cache_limit: int = 100_000,
    ) -> None:
        if redis_async is None:
            raise RuntimeError('redis package is not installed; install dependency to use ValkeyEventLog')
        if max_traces <= 0:
            raise ValueError('max_traces must be > 0')
        if max_events_per_context <= 0:
            raise ValueError('max_events_per_context must be > 0')
        if context_ttl_seconds is not None and context_ttl_seconds <= 0:
            raise ValueError('context_ttl_seconds must be > 0 when provided')
        if context_cache_limit <= 0:
            raise ValueError('context_cache_limit must be > 0')

        self._namespace = namespace
        self._max_traces = max_traces
        self._max_events_per_context = max_events_per_context
        self._context_ttl_seconds = context_ttl_seconds
        self._context_cache_limit = context_cache_limit
        self._root_context_by_context: dict[str, str] = {}
        self._client = redis_async.Redis(
            host=host,
            port=port,
            db=db,
            password=password,
            decode_responses=True,
            encoding='utf-8',
        )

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

        root_id = context_id or new_id()
        now = utc_now_iso()
        seq = int(await self._client.incr(self._trace_seq_key()))
        ctx_key = self._ctx_key(root_id)

        payload = {
            'context_id': root_id,
            'parent_context_id': '',
            'root_context_id': root_id,
            'kind': kind,
            'name': name or '',
            'created_at_utc': now,
            'metadata_json': json.dumps(dict(metadata or {}), ensure_ascii=False),
        }
        pipe = self._client.pipeline(transaction=False)
        pipe.hset(ctx_key, mapping=payload)
        pipe.zadd(self._traces_key(), {root_id: seq})
        if self._context_ttl_seconds is not None:
            pipe.expire(ctx_key, self._context_ttl_seconds)
            pipe.expire(self._events_key(root_id), self._context_ttl_seconds)
            pipe.expire(self._children_key(root_id), self._context_ttl_seconds)
        await pipe.execute()
        self._cache_root_context(root_id, root_id)
        await self._trim_traces()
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

        root_context_id = await self._resolve_root_context(parent_context_id)
        if root_context_id is None:
            raise KeyError(f'parent context not found: {parent_context_id}')

        child_id = context_id or new_id()
        now = utc_now_iso()
        ctx_key = self._ctx_key(child_id)
        parent_children_key = self._children_key(parent_context_id)

        payload = {
            'context_id': child_id,
            'parent_context_id': parent_context_id,
            'root_context_id': root_context_id,
            'kind': kind,
            'name': name or '',
            'created_at_utc': now,
            'metadata_json': json.dumps(dict(metadata or {}), ensure_ascii=False),
        }
        pipe = self._client.pipeline(transaction=False)
        pipe.hset(ctx_key, mapping=payload)
        pipe.rpush(parent_children_key, child_id)
        if self._context_ttl_seconds is not None:
            pipe.expire(ctx_key, self._context_ttl_seconds)
            pipe.expire(self._events_key(child_id), self._context_ttl_seconds)
            pipe.expire(self._children_key(child_id), self._context_ttl_seconds)
            pipe.expire(parent_children_key, self._context_ttl_seconds)
        await pipe.execute()
        self._cache_root_context(child_id, root_context_id)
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

        root_context_id = await self._resolve_root_context(context_id)
        if root_context_id is None:
            raise KeyError(f'context not found: {context_id}')

        entry = EventLogEntry(
            entry_id=new_id(),
            context_id=context_id,
            root_context_id=root_context_id,
            timestamp_utc=utc_now_iso(),
            level=level,
            event=event,
            message=message,
            data=dict(data or {}),
        )

        await self._append_entries([entry])
        return entry

    async def append_many(
        self,
        *,
        items: list[tuple[str, EventLogLevel, str, str | None, dict[str, JsonValue]]],
    ) -> list[EventLogEntry]:
        if not items:
            return []

        unresolved_context_ids = [item[0] for item in items if item[0] not in self._root_context_by_context]
        if unresolved_context_ids:
            pipe = self._client.pipeline(transaction=False)
            for context_id in unresolved_context_ids:
                pipe.hget(self._ctx_key(context_id), 'root_context_id')
            roots = await pipe.execute()
            for context_id, root in zip(unresolved_context_ids, roots, strict=False):
                if isinstance(root, str) and root:
                    self._cache_root_context(context_id, root)

        entries: list[EventLogEntry] = []
        for context_id, level, event, message, data in items:
            root_context_id = self._root_context_by_context.get(context_id)
            if root_context_id is None:
                continue
            entries.append(
                EventLogEntry(
                    entry_id=new_id(),
                    context_id=context_id,
                    root_context_id=root_context_id,
                    timestamp_utc=utc_now_iso(),
                    level=level,
                    event=event,
                    message=message,
                    data=dict(data),
                )
            )

        await self._append_entries(entries)
        return entries

    async def get_subtree(self, *, context_id: str) -> EventLogContextNode | None:
        return await self._load_context_node(context_id)

    async def recent_traces(self, *, limit: int) -> list[EventLogContextNode]:
        if limit <= 0:
            return []
        root_ids = await self._client.zrevrange(self._traces_key(), 0, limit - 1)
        out: list[EventLogContextNode] = []
        for root_id in root_ids:
            node = await self._load_context_node(root_id)
            if node is not None:
                out.append(node)
        return out

    async def close(self) -> None:
        self._root_context_by_context.clear()
        await self._client.aclose()

    async def _append_entries(self, entries: list[EventLogEntry]) -> None:
        if not entries:
            return

        pipe = self._client.pipeline(transaction=False)
        for entry in entries:
            events_key = self._events_key(entry.context_id)
            ctx_key = self._ctx_key(entry.context_id)
            children_key = self._children_key(entry.context_id)
            pipe.rpush(events_key, json.dumps(entry.to_dict(), ensure_ascii=False))
            pipe.ltrim(events_key, -self._max_events_per_context, -1)
            if self._context_ttl_seconds is not None:
                pipe.expire(events_key, self._context_ttl_seconds)
                pipe.expire(ctx_key, self._context_ttl_seconds)
                pipe.expire(children_key, self._context_ttl_seconds)
        await pipe.execute()

    async def _trim_traces(self) -> None:
        total = int(await self._client.zcard(self._traces_key()))
        if total <= self._max_traces:
            return
        excess = total - self._max_traces
        await self._client.zremrangebyrank(self._traces_key(), 0, excess - 1)

    async def _resolve_root_context(self, context_id: str) -> str | None:
        cached = self._root_context_by_context.get(context_id)
        if cached is not None:
            return cached

        root_context_id = await self._client.hget(self._ctx_key(context_id), 'root_context_id')
        if not isinstance(root_context_id, str) or not root_context_id:
            return None

        self._cache_root_context(context_id, root_context_id)
        return root_context_id

    def _cache_root_context(self, context_id: str, root_context_id: str) -> None:
        if len(self._root_context_by_context) >= self._context_cache_limit:
            self._root_context_by_context.clear()
        self._root_context_by_context[context_id] = root_context_id

    async def _load_context_node(self, context_id: str) -> EventLogContextNode | None:
        pipe = self._client.pipeline(transaction=False)
        pipe.hgetall(self._ctx_key(context_id))
        pipe.lrange(self._events_key(context_id), 0, -1)
        pipe.lrange(self._children_key(context_id), 0, -1)
        raw_payload, raw_events, child_ids = await pipe.execute()

        if not raw_payload:
            return None

        events: list[EventLogEntry] = []
        for raw_item in raw_events:
            try:
                payload = json.loads(raw_item)
            except Exception:
                continue
            level_raw = str(payload.get('level', 'INFO')).upper()
            level = EventLogLevel(level_raw) if level_raw in EventLogLevel.__members__ else EventLogLevel.INFO
            events.append(
                EventLogEntry(
                    entry_id=str(payload.get('entry_id', '')),
                    context_id=str(payload.get('context_id', context_id)),
                    root_context_id=str(payload.get('root_context_id', raw_payload.get('root_context_id', context_id))),
                    timestamp_utc=str(payload.get('timestamp_utc', raw_payload.get('created_at_utc', utc_now_iso()))),
                    level=level,
                    event=str(payload.get('event', '')),
                    message=str(payload.get('message')) if payload.get('message') is not None else None,
                    data=dict(payload.get('data', {})) if isinstance(payload.get('data'), dict) else {},
                )
            )

        children: list[EventLogContextNode] = []
        for child_id in child_ids:
            child = await self._load_context_node(child_id)
            if child is not None:
                children.append(child)

        metadata: dict[str, JsonValue] = {}
        raw_metadata = raw_payload.get('metadata_json', '')
        if raw_metadata:
            try:
                parsed_metadata = json.loads(raw_metadata)
                if isinstance(parsed_metadata, dict):
                    metadata = parsed_metadata
            except Exception:
                metadata = {}

        parent_context_id = raw_payload.get('parent_context_id') or None
        name = raw_payload.get('name') or None

        return EventLogContextNode(
            context_id=str(raw_payload.get('context_id', context_id)),
            parent_context_id=str(parent_context_id) if parent_context_id is not None else None,
            root_context_id=str(raw_payload.get('root_context_id', context_id)),
            kind=str(raw_payload.get('kind', 'unknown')),
            name=str(name) if name is not None else None,
            created_at_utc=str(raw_payload.get('created_at_utc', utc_now_iso())),
            metadata=metadata,
            events=events,
            children=children,
        )

    def _trace_seq_key(self) -> str:
        return f'{self._namespace}:trace-seq'

    def _traces_key(self) -> str:
        return f'{self._namespace}:traces'

    def _ctx_key(self, context_id: str) -> str:
        return f'{self._namespace}:ctx:{context_id}'

    def _events_key(self, context_id: str) -> str:
        return f'{self._namespace}:ctx:{context_id}:events'

    def _children_key(self, context_id: str) -> str:
        return f'{self._namespace}:ctx:{context_id}:children'
