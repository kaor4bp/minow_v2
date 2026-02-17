from __future__ import annotations

import asyncio
from dataclasses import dataclass

from minow.core.event_log.common import new_id, utc_now_iso
from minow.core.event_log.models import EventLogContextNode, EventLogEntry, EventLogLevel
from minow.core.event_log.protocol import EventLog
from minow.core.schemas.types import JsonValue


@dataclass(slots=True, frozen=True)
class _QueuedCreateRootContext:
    context_id: str
    kind: str
    name: str | None
    metadata: dict[str, JsonValue]


@dataclass(slots=True, frozen=True)
class _QueuedCreateChildContext:
    context_id: str
    parent_context_id: str
    kind: str
    name: str | None
    metadata: dict[str, JsonValue]


@dataclass(slots=True, frozen=True)
class _QueuedEvent:
    context_id: str
    level: EventLogLevel
    event: str
    message: str | None
    data: dict[str, JsonValue]


_QueueItem = _QueuedCreateRootContext | _QueuedCreateChildContext | _QueuedEvent | None


class BufferedEventLog:
    def __init__(
        self,
        backend: EventLog,
        *,
        max_queue_size: int = 20_000,
        drop_when_full: bool = False,
        worker_idle_shutdown_seconds: float = 0.5,
    ) -> None:
        if max_queue_size <= 0:
            raise ValueError('max_queue_size must be > 0')
        if worker_idle_shutdown_seconds <= 0:
            raise ValueError('worker_idle_shutdown_seconds must be > 0')
        self._backend = backend
        self._queue: asyncio.Queue[_QueueItem] = asyncio.Queue(maxsize=max_queue_size)
        self._drop_when_full = drop_when_full
        self._worker_idle_shutdown_seconds = worker_idle_shutdown_seconds
        self._worker_task: asyncio.Task[None] | None = None
        self._dropped_events = 0
        self._failed_operations = 0
        self._closed = False

    async def create_root_context(
        self,
        *,
        context_id: str | None = None,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str:
        if self._closed:
            return await self._backend.create_root_context(
                context_id=context_id,
                kind=kind,
                name=name,
                metadata=metadata,
            )

        self._ensure_worker_started()
        queued_context_id = context_id or new_id()
        await self._queue.put(
            _QueuedCreateRootContext(
                context_id=queued_context_id,
                kind=kind,
                name=name,
                metadata=dict(metadata or {}),
            )
        )
        return queued_context_id

    async def create_child_context(
        self,
        *,
        context_id: str | None = None,
        parent_context_id: str,
        kind: str,
        name: str | None = None,
        metadata: dict[str, JsonValue] | None = None,
    ) -> str:
        if self._closed:
            return await self._backend.create_child_context(
                context_id=context_id,
                parent_context_id=parent_context_id,
                kind=kind,
                name=name,
                metadata=metadata,
            )

        self._ensure_worker_started()
        queued_context_id = context_id or new_id()
        await self._queue.put(
            _QueuedCreateChildContext(
                context_id=queued_context_id,
                parent_context_id=parent_context_id,
                kind=kind,
                name=name,
                metadata=dict(metadata or {}),
            )
        )
        return queued_context_id

    async def append(
        self,
        *,
        context_id: str,
        level: EventLogLevel,
        event: str,
        message: str | None = None,
        data: dict[str, JsonValue] | None = None,
    ) -> EventLogEntry:
        if self._closed:
            return await self._backend.append(
                context_id=context_id,
                level=level,
                event=event,
                message=message,
                data=data,
            )

        self._ensure_worker_started()

        queued = _QueuedEvent(
            context_id=context_id,
            level=level,
            event=event,
            message=message,
            data=dict(data or {}),
        )
        if self._drop_when_full:
            try:
                self._queue.put_nowait(queued)
            except asyncio.QueueFull:
                self._dropped_events += 1
                return _queued_stub_entry(
                    context_id=context_id,
                    level=EventLogLevel.WARNING,
                    event='event_log.dropped',
                    message='event dropped because queue is full',
                    data={'dropped_total': self._dropped_events},
                )
        else:
            await self._queue.put(queued)

        return _queued_stub_entry(
            context_id=context_id,
            level=level,
            event=event,
            message=message,
            data=data or {},
        )

    async def get_subtree(self, *, context_id: str) -> EventLogContextNode | None:
        await self._flush_queue()
        return await self._backend.get_subtree(context_id=context_id)

    async def recent_traces(self, *, limit: int) -> list[EventLogContextNode]:
        await self._flush_queue()
        return await self._backend.recent_traces(limit=limit)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._ensure_worker_started()
        worker_task = self._worker_task
        if worker_task is not None and not worker_task.done():
            await self._queue.put(None)
            await self._flush_queue()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
        self._worker_task = None
        await self._backend.close()

    def _ensure_worker_started(self) -> None:
        if self._worker_task is not None and self._worker_task.done():
            self._worker_task = None
        if self._worker_task is not None:
            return
        self._worker_task = asyncio.create_task(self._worker(), name='minow-event-log-worker')

    async def _worker(self) -> None:
        batch_limit = 256
        try:
            while True:
                try:
                    item = await asyncio.wait_for(
                        self._queue.get(),
                        timeout=self._worker_idle_shutdown_seconds,
                    )
                except asyncio.TimeoutError:
                    # Auto-stop idle worker to avoid leaked pending tasks in
                    # environments that do not drive ASGI lifespan shutdown.
                    if self._queue.empty():
                        break
                    continue

                if item is None:
                    self._queue.task_done()
                    break

                batch: list[_QueueItem] = [item]
                closing = False
                for _ in range(batch_limit - 1):
                    try:
                        next_item = self._queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    if next_item is None:
                        self._queue.task_done()
                        closing = True
                        break
                    batch.append(next_item)

                try:
                    await self._process_batch(batch)
                finally:
                    for _ in batch:
                        self._queue.task_done()

                if closing:
                    break
        finally:
            self._worker_task = None

    async def _process_batch(self, batch: list[_QueueItem]) -> None:
        events_batch: list[_QueuedEvent] = []

        async def flush_events() -> None:
            if not events_batch:
                return

            append_many = getattr(self._backend, 'append_many', None)
            if callable(append_many):
                try:
                    payload = [
                        (item.context_id, item.level, item.event, item.message, item.data) for item in events_batch
                    ]
                    await append_many(items=payload)
                except Exception:
                    self._failed_operations += len(events_batch)
                finally:
                    events_batch.clear()
                    return

            for queued in events_batch:
                try:
                    await self._backend.append(
                        context_id=queued.context_id,
                        level=queued.level,
                        event=queued.event,
                        message=queued.message,
                        data=queued.data,
                    )
                except KeyError:
                    self._failed_operations += 1
                except Exception:
                    self._failed_operations += 1
            events_batch.clear()

        for item in batch:
            if item is None:
                continue

            if isinstance(item, _QueuedEvent):
                events_batch.append(item)
                continue

            await flush_events()

            if isinstance(item, _QueuedCreateRootContext):
                try:
                    await self._backend.create_root_context(
                        context_id=item.context_id,
                        kind=item.kind,
                        name=item.name,
                        metadata=item.metadata,
                    )
                except Exception:
                    self._failed_operations += 1
                continue

            if isinstance(item, _QueuedCreateChildContext):
                try:
                    await self._backend.create_child_context(
                        context_id=item.context_id,
                        parent_context_id=item.parent_context_id,
                        kind=item.kind,
                        name=item.name,
                        metadata=item.metadata,
                    )
                except Exception:
                    self._failed_operations += 1
                continue

        await flush_events()

    async def _flush_queue(self) -> None:
        await self._queue.join()

    def stats(self) -> dict[str, int | bool | str]:
        worker_alive = self._worker_task is not None and not self._worker_task.done()
        return {
            'kind': 'buffered',
            'queue_size': self._queue.qsize(),
            'queue_max_size': self._queue.maxsize,
            'dropped_events': self._dropped_events,
            'failed_operations': self._failed_operations,
            'drop_when_full': self._drop_when_full,
            'worker_alive': worker_alive,
            'closed': self._closed,
        }


def _queued_stub_entry(
    *,
    context_id: str,
    level: EventLogLevel,
    event: str,
    message: str | None,
    data: dict[str, JsonValue],
) -> EventLogEntry:
    return EventLogEntry(
        entry_id=new_id(),
        context_id=context_id,
        root_context_id='queued',
        timestamp_utc=utc_now_iso(),
        level=level,
        event=event,
        message=message,
        data=dict(data),
    )
