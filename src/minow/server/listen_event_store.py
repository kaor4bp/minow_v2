from __future__ import annotations

import asyncio
import json
import sqlite3
from collections import deque
from dataclasses import asdict
from typing import Protocol

from minow.core.http.orchestrator_v2 import ListenCaptureEvent

try:
    from diskcache import Cache
except ModuleNotFoundError:  # pragma: no cover - optional dependency fallback
    Cache = None  # type: ignore[assignment]


class ListenEventStore(Protocol):
    async def append(self, event: ListenCaptureEvent) -> None: ...

    async def recent(self, limit: int) -> list[ListenCaptureEvent]: ...

    async def close(self) -> None: ...


class InMemoryListenEventStore:
    def __init__(self, *, max_events: int = 2000) -> None:
        if max_events <= 0:
            raise ValueError('max_events must be > 0')
        self._events: deque[ListenCaptureEvent] = deque(maxlen=max_events)

    async def append(self, event: ListenCaptureEvent) -> None:
        self._events.append(event)

    async def recent(self, limit: int) -> list[ListenCaptureEvent]:
        if limit <= 0:
            return []
        return list(self._events)[-limit:]

    async def close(self) -> None:
        return


class SqliteListenEventStore:
    def __init__(self, path: str, *, max_events: int = 2000, reset_on_start: bool = True) -> None:
        if max_events <= 0:
            raise ValueError('max_events must be > 0')
        self._path = path
        self._max_events = max_events
        self._init_db(reset_on_start=reset_on_start)

    async def append(self, event: ListenCaptureEvent) -> None:
        await asyncio.to_thread(self._append_sync, event)

    async def recent(self, limit: int) -> list[ListenCaptureEvent]:
        if limit <= 0:
            return []
        return await asyncio.to_thread(self._recent_sync, limit)

    async def close(self) -> None:
        return

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, isolation_level=None, check_same_thread=False)
        conn.execute('PRAGMA journal_mode=WAL;')
        conn.execute('PRAGMA synchronous=NORMAL;')
        return conn

    def _init_db(self, *, reset_on_start: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                'CREATE TABLE IF NOT EXISTS listen_events ('
                'seq INTEGER PRIMARY KEY AUTOINCREMENT, '
                'payload TEXT NOT NULL'
                ');'
            )
            if reset_on_start:
                conn.execute('DELETE FROM listen_events;')

    def _append_sync(self, event: ListenCaptureEvent) -> None:
        payload = json.dumps(asdict(event), ensure_ascii=False, separators=(',', ':'))
        with self._connect() as conn:
            conn.execute('INSERT INTO listen_events(payload) VALUES (?);', (payload,))
            conn.execute(
                'DELETE FROM listen_events WHERE seq <= (SELECT COALESCE(MAX(seq), 0) - ? FROM listen_events);',
                (self._max_events,),
            )

    def _recent_sync(self, limit: int) -> list[ListenCaptureEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                'SELECT payload FROM listen_events ORDER BY seq DESC LIMIT ?;',
                (limit,),
            ).fetchall()
        rows.reverse()
        out: list[ListenCaptureEvent] = []
        for (payload,) in rows:
            out.append(ListenCaptureEvent(**json.loads(payload)))
        return out


class DiskCacheListenEventStore:
    _SEQ_KEY = '__minow_listen_event_seq__'
    _EVENT_KEY_PREFIX = 'listen:event:'

    def __init__(
        self,
        directory: str,
        *,
        max_events: int = 2000,
        reset_on_start: bool = True,
    ) -> None:
        if Cache is None:
            raise RuntimeError('diskcache is not installed; install dependency to use DiskCacheListenEventStore')
        if max_events <= 0:
            raise ValueError('max_events must be > 0')
        self._cache = Cache(directory)
        self._max_events = max_events
        if reset_on_start:
            self._cache.clear()

    async def append(self, event: ListenCaptureEvent) -> None:
        await asyncio.to_thread(self._append_sync, event)

    async def recent(self, limit: int) -> list[ListenCaptureEvent]:
        if limit <= 0:
            return []
        return await asyncio.to_thread(self._recent_sync, limit)

    async def close(self) -> None:
        await asyncio.to_thread(self._cache.close)

    def _append_sync(self, event: ListenCaptureEvent) -> None:
        with self._cache.transact():
            seq = int(self._cache.get(self._SEQ_KEY, default=0)) + 1
            self._cache.set(self._SEQ_KEY, seq)
            self._cache.set(self._event_key(seq), asdict(event))
            stale_seq = seq - self._max_events
            if stale_seq > 0:
                self._cache.delete(self._event_key(stale_seq))

    def _recent_sync(self, limit: int) -> list[ListenCaptureEvent]:
        seq = int(self._cache.get(self._SEQ_KEY, default=0))
        if seq <= 0:
            return []
        start = max(1, seq - limit + 1)
        out: list[ListenCaptureEvent] = []
        for item_seq in range(start, seq + 1):
            payload = self._cache.get(self._event_key(item_seq), default=None)
            if payload is None:
                continue
            out.append(ListenCaptureEvent(**payload))
        return out

    @classmethod
    def _event_key(cls, seq: int) -> str:
        return f'{cls._EVENT_KEY_PREFIX}{seq:020d}'
