from __future__ import annotations

import pytest

pytest.importorskip('diskcache')

from minow.core.event_log import BufferedEventLog, DiskCacheEventLog, EventLogLevel


@pytest.mark.asyncio
async def test_diskcache_event_log_persists_tree(tmp_path) -> None:
    log = DiskCacheEventLog(str(tmp_path / 'event-log'), max_traces=10, max_events_per_context=10)

    root_id = await log.create_root_context(kind='http_request', name='GET /health')
    child_id = await log.create_child_context(parent_context_id=root_id, kind='route', name='route:health')
    await log.append(context_id=child_id, level=EventLogLevel.INFO, event='route.succeeded', data={'status': 200})

    trace = await log.get_subtree(context_id=root_id)
    assert trace is not None
    assert trace.context_id == root_id
    assert len(trace.children) == 1
    assert trace.children[0].context_id == child_id
    assert trace.children[0].events[0].event == 'route.succeeded'

    await log.close()


@pytest.mark.asyncio
async def test_buffered_event_log_flushes_before_read(tmp_path) -> None:
    backend = DiskCacheEventLog(str(tmp_path / 'event-log-buffered'), max_traces=10, max_events_per_context=10)
    log = BufferedEventLog(backend, max_queue_size=100)

    root_id = await log.create_root_context(kind='http_request', name='GET /buffered')
    await log.append(context_id=root_id, level=EventLogLevel.INFO, event='request.received')

    traces = await log.recent_traces(limit=5)
    assert len(traces) == 1
    assert traces[0].events[0].event == 'request.received'

    await log.close()
