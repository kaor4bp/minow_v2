from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import httpx
import pytest

from minow.server.app import create_app
from minow.server.mock_upstream_app import create_mock_upstream_app


class _LargePayloadReport:
    __slots__ = (
        'name',
        'payload_mb',
        'total_requests',
        'concurrency',
        'elapsed_s',
        'rps',
        'throughput_mib_s',
        'p50_ms',
        'p95_ms',
        'p99_ms',
        'errors',
    )

    def __init__(
        self,
        *,
        name: str,
        payload_mb: int,
        total_requests: int,
        concurrency: int,
        elapsed_s: float,
        rps: float,
        throughput_mib_s: float,
        p50_ms: float,
        p95_ms: float,
        p99_ms: float,
        errors: int,
    ) -> None:
        self.name = name
        self.payload_mb = payload_mb
        self.total_requests = total_requests
        self.concurrency = concurrency
        self.elapsed_s = elapsed_s
        self.rps = rps
        self.throughput_mib_s = throughput_mib_s
        self.p50_ms = p50_ms
        self.p95_ms = p95_ms
        self.p99_ms = p99_ms
        self.errors = errors


def _percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    if p <= 0:
        return sorted_values[0]
    if p >= 100:
        return sorted_values[-1]
    idx = int((len(sorted_values) - 1) * (p / 100.0))
    return sorted_values[idx]


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == '':
        return default
    value = raw.strip().lower()
    if value in {'1', 'true', 'yes', 'on'}:
        return True
    if value in {'0', 'false', 'no', 'off'}:
        return False
    return default


def _parse_payload_sizes_mb(raw: str | None) -> list[int]:
    if raw is None or raw.strip() == '':
        return [5, 30]
    result: list[int] = []
    for piece in raw.split(','):
        item = piece.strip()
        if not item:
            continue
        value = int(item)
        if value <= 0:
            raise ValueError('payload size must be > 0')
        result.append(value)
    if not result:
        raise ValueError('payload sizes list is empty')
    return result


def _build_binary_payload(size_mb: int) -> bytes:
    target = size_mb * 1024 * 1024
    block = b'MINOW-LISTEN-PROXY-LOAD-'
    repeats = (target // len(block)) + 1
    payload = (block * repeats)[:target]
    return payload


async def _run_load(
    *,
    app,
    scenario_name: str,
    request_path: str,
    request_body: bytes,
    total_requests: int,
    concurrency: int,
) -> _LargePayloadReport:
    latencies_ms: list[float] = []
    errors = 0
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(concurrency)

    headers = {'content-type': 'application/octet-stream'}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://minow.local') as client:
        started = time.perf_counter()

        async def _one() -> None:
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                response = await client.post(request_path, content=request_body, headers=headers)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                async with lock:
                    latencies_ms.append(elapsed_ms)
                    if response.status_code >= 400:
                        errors += 1

        await asyncio.gather(*(_one() for _ in range(total_requests)))
        elapsed_s = time.perf_counter() - started

    sorted_lat = sorted(latencies_ms)
    payload_mb = max(1, len(request_body) // (1024 * 1024))
    total_mib = (len(request_body) * total_requests) / (1024 * 1024)
    throughput_mib_s = (total_mib / elapsed_s) if elapsed_s > 0 else 0.0

    return _LargePayloadReport(
        name=scenario_name,
        payload_mb=payload_mb,
        total_requests=total_requests,
        concurrency=concurrency,
        elapsed_s=elapsed_s,
        rps=(total_requests / elapsed_s) if elapsed_s > 0 else 0.0,
        throughput_mib_s=throughput_mib_s,
        p50_ms=_percentile(sorted_lat, 50),
        p95_ms=_percentile(sorted_lat, 95),
        p99_ms=_percentile(sorted_lat, 99),
        errors=errors,
    )


def _print_reports(reports: list[_LargePayloadReport]) -> None:
    print('\nproxy+listen large payload scenarios')
    for report in reports:
        print(
            (
                f'  - {report.name}: payload={report.payload_mb}MiB, '
                f'requests={report.total_requests}, concurrency={report.concurrency}, '
                f'elapsed={report.elapsed_s:.3f}s, rps={report.rps:.3f}, '
                f'throughput={report.throughput_mib_s:.2f} MiB/s, '
                f'p50={report.p50_ms:.2f}ms, p95={report.p95_ms:.2f}ms, '
                f'p99={report.p99_ms:.2f}ms, errors={report.errors}'
            )
        )


def _cleanup_spool_files(events: list[dict[str, object]]) -> None:
    for event in events:
        path = event.get('spool_file_path')
        if not isinstance(path, str) or not path:
            continue
        Path(path).unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_http_load_proxy_listen_large_payloads() -> None:
    if not _env_bool('MINOW_HTTP_LARGE_LOAD_ENABLED', False):
        pytest.skip('set MINOW_HTTP_LARGE_LOAD_ENABLED=1 to run heavy proxy+listen load scenarios')

    total_requests = int(os.getenv('MINOW_HTTP_LARGE_LOAD_TOTAL_REQUESTS', '12'))
    concurrency = int(os.getenv('MINOW_HTTP_LARGE_LOAD_CONCURRENCY', '2'))
    payload_sizes_mb = _parse_payload_sizes_mb(os.getenv('MINOW_HTTP_LARGE_PAYLOAD_SIZES_MB', '5,30'))
    if total_requests <= 0 or concurrency <= 0:
        raise AssertionError('MINOW_HTTP_LARGE_LOAD_TOTAL_REQUESTS and MINOW_HTTP_LARGE_LOAD_CONCURRENCY must be > 0')

    upstream_app = create_mock_upstream_app()
    app = create_app()
    await app.state.proxy_http_client.aclose()
    upstream_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=upstream_app),
        base_url='http://upstream.local',
        follow_redirects=False,
        timeout=60.0,
    )
    app.state.proxy_http_client = upstream_client
    app.state.http_orchestrator._proxy_http_client = upstream_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'load_proxy_listen_large',
                'match': {'path': '/api/load/listen-large', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {'scheme': 'http', 'host': 'upstream.local', 'path': '/upstream/ingest'}
                        },
                    }
                ],
            }
        ],
        'listen_taps': [
            {
                'id': 'tap_proxy_listen_large',
                'match': {'path': '/api/load/listen-large', 'method': ['POST']},
                'capture': {'request_body': True, 'response_body': False},
            }
        ],
    }

    events: list[dict[str, object]] = []
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://minow.local') as client:
            replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
            assert replace.status_code == 200

        reports: list[_LargePayloadReport] = []
        for size_mb in payload_sizes_mb:
            payload = _build_binary_payload(size_mb)
            report = await _run_load(
                app=app,
                scenario_name=f'proxy_listen_{size_mb}mb',
                request_path='/api/load/listen-large',
                request_body=payload,
                total_requests=total_requests,
                concurrency=concurrency,
            )
            reports.append(report)

        if _env_bool('MINOW_HTTP_LOAD_PRINT_REPORTS', False):
            _print_reports(reports)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://minow.local') as client:
            listen_response = await client.get(
                '/minow/admin/listen-events',
                params={'limit': max(100, total_requests * len(payload_sizes_mb))},
            )
            assert listen_response.status_code == 200
            events_payload = listen_response.json()
            events = events_payload.get('events', [])

        assert all(report.errors == 0 for report in reports)
        assert events, 'expected listen events for proxy+listen heavy scenarios'
        assert any(isinstance(event.get('spool_file_path'), str) and event.get('spool_file_path') for event in events)
    finally:
        _cleanup_spool_files(events)
        await app.state.proxy_http_client.aclose()
