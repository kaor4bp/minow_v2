from __future__ import annotations

import asyncio

import pytest

from minow.core.event_log import BufferedEventLog, EventLogLevel, InMemoryEventLog


@pytest.mark.asyncio
async def test_event_log_builds_nested_tree() -> None:
    log = InMemoryEventLog(max_traces=10, max_events_per_context=10)

    root_id = await log.create_root_context(kind='http_request', name='GET /search')
    await log.append(context_id=root_id, level=EventLogLevel.INFO, event='request.received', data={'path': '/search'})

    route_id = await log.create_child_context(parent_context_id=root_id, kind='route', name='route:search')
    await log.append(context_id=route_id, level=EventLogLevel.INFO, event='route.selected', data={'route_id': 'search'})

    action_id = await log.create_child_context(parent_context_id=route_id, kind='action', name='proxy')
    await log.append(context_id=action_id, level=EventLogLevel.DEBUG, event='proxy.request_dispatch')

    traces = await log.recent_traces(limit=5)
    assert len(traces) == 1

    root = traces[0]
    assert root.context_id == root_id
    assert root.kind == 'http_request'
    assert len(root.children) == 1
    assert root.children[0].context_id == route_id
    assert root.children[0].children[0].context_id == action_id
    assert root.children[0].children[0].events[0].event == 'proxy.request_dispatch'


@pytest.mark.asyncio
async def test_event_log_trims_old_traces() -> None:
    log = InMemoryEventLog(max_traces=2, max_events_per_context=10)

    first_root = await log.create_root_context(kind='http_request', name='first')
    await log.create_root_context(kind='http_request', name='second')
    third_root = await log.create_root_context(kind='http_request', name='third')

    assert await log.get_subtree(context_id=first_root) is None
    assert await log.get_subtree(context_id=third_root) is not None

    traces = await log.recent_traces(limit=10)
    assert len(traces) == 2


class _SlowBackend:
    def __init__(self) -> None:
        self._inner = InMemoryEventLog(max_traces=10, max_events_per_context=100)
        self._gate = asyncio.Event()
        self._gate.clear()

    async def create_root_context(  # noqa: ANN001
        self,
        *,
        context_id: str | None = None,
        kind: str,
        name: str | None = None,
        metadata=None,
    ) -> str:
        return await self._inner.create_root_context(
            context_id=context_id,
            kind=kind,
            name=name,
            metadata=metadata,
        )

    async def create_child_context(  # noqa: ANN001
        self,
        *,
        context_id: str | None = None,
        parent_context_id: str,
        kind: str,
        name: str | None = None,
        metadata=None,
    ) -> str:
        return await self._inner.create_child_context(
            context_id=context_id,
            parent_context_id=parent_context_id,
            kind=kind,
            name=name,
            metadata=metadata,
        )

    async def append(self, *, context_id: str, level: EventLogLevel, event: str, message=None, data=None):  # noqa: ANN001
        await self._gate.wait()
        return await self._inner.append(
            context_id=context_id,
            level=level,
            event=event,
            message=message,
            data=data,
        )

    async def get_subtree(self, *, context_id: str):
        return await self._inner.get_subtree(context_id=context_id)

    async def recent_traces(self, *, limit: int):
        return await self._inner.recent_traces(limit=limit)

    async def close(self) -> None:
        await self._inner.close()

    def release(self) -> None:
        self._gate.set()


@pytest.mark.asyncio
async def test_buffered_event_log_applies_backpressure_when_queue_is_full() -> None:
    backend = _SlowBackend()
    log = BufferedEventLog(backend, max_queue_size=1, drop_when_full=False)
    root_id = await log.create_root_context(kind='http_request', name='GET /bp')

    task1 = asyncio.create_task(log.append(context_id=root_id, level=EventLogLevel.INFO, event='e1'))
    await asyncio.sleep(0)
    task2 = asyncio.create_task(log.append(context_id=root_id, level=EventLogLevel.INFO, event='e2'))
    await asyncio.sleep(0)
    task3 = asyncio.create_task(log.append(context_id=root_id, level=EventLogLevel.INFO, event='e3'))

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(asyncio.shield(task3), timeout=0.05)

    backend.release()
    await asyncio.gather(task1, task2, task3)
    await log.close()
