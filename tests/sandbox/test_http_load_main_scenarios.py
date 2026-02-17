from __future__ import annotations

import asyncio
import gzip
import json
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from minow.server.app import create_app
from minow.server.mock_upstream_app import create_mock_upstream_app


@dataclass(slots=True)
class _ScenarioReport:
    name: str
    total_requests: int
    concurrency: int
    elapsed_s: float
    rps: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    errors: int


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


def _print_reports(title: str, reports: list[_ScenarioReport]) -> None:
    print(f'\n{title}')
    for report in reports:
        print(
            (
                f'  - {report.name}: requests={report.total_requests}, '
                f'concurrency={report.concurrency}, elapsed={report.elapsed_s:.3f}s, '
                f'rps={report.rps:.2f}, p50={report.p50_ms:.2f}ms, '
                f'p95={report.p95_ms:.2f}ms, p99={report.p99_ms:.2f}ms, '
                f'errors={report.errors}'
            )
        )


async def _run_load(
    *,
    name: str,
    app,
    request_path: str,
    request_kwargs: dict[str, Any],
    total_requests: int,
    concurrency: int,
) -> _ScenarioReport:
    latencies_ms: list[float] = []
    errors = 0
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://minow.local') as client:
        started = time.perf_counter()

        async def _one() -> None:
            nonlocal errors
            async with sem:
                t0 = time.perf_counter()
                response = await client.post(request_path, **request_kwargs)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                async with lock:
                    latencies_ms.append(elapsed_ms)
                    if response.status_code >= 400:
                        errors += 1

        await asyncio.gather(*(_one() for _ in range(total_requests)))
        elapsed_s = time.perf_counter() - started

    sorted_lat = sorted(latencies_ms)
    return _ScenarioReport(
        name=name,
        total_requests=total_requests,
        concurrency=concurrency,
        elapsed_s=elapsed_s,
        rps=(total_requests / elapsed_s) if elapsed_s > 0 else 0.0,
        p50_ms=_percentile(sorted_lat, 50),
        p95_ms=_percentile(sorted_lat, 95),
        p99_ms=_percentile(sorted_lat, 99),
        errors=errors,
    )


@pytest.mark.asyncio
async def test_http_load_main_scenarios() -> None:
    total_requests = int(os.getenv('MINOW_HTTP_LOAD_TOTAL_REQUESTS', '100'))
    concurrency = int(os.getenv('MINOW_HTTP_LOAD_CONCURRENCY', '20'))
    if total_requests <= 0 or concurrency <= 0:
        raise AssertionError('MINOW_HTTP_LOAD_TOTAL_REQUESTS and MINOW_HTTP_LOAD_CONCURRENCY must be > 0')

    upstream_app = create_mock_upstream_app()
    app = create_app()
    await app.state.proxy_http_client.aclose()
    upstream_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=upstream_app),
        base_url='http://upstream.local',
        follow_redirects=False,
        timeout=30.0,
    )
    app.state.proxy_http_client = upstream_client
    app.state.http_orchestrator._proxy_http_client = upstream_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'load_plain',
                'match': {'path': '/api/load/plain', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {'scheme': 'http', 'host': 'upstream.local', 'path': '/upstream/ingest'}
                        },
                    }
                ],
            },
            {
                'id': 'load_gzip',
                'match': {'path': '/api/load/gzip', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {'scheme': 'http', 'host': 'upstream.local', 'path': '/upstream/ingest'}
                        },
                    }
                ],
            },
        ],
    }

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://minow.local') as client:
            replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
            assert replace.status_code == 200

        payload_plain = json.dumps({'items': [{'id': str(i)} for i in range(200)]}, separators=(',', ':')).encode(
            'utf-8'
        )
        payload_gzip = gzip.compress(payload_plain)

        scenarios = [
            (
                'plain_proxy_ingest',
                '/api/load/plain',
                {'content': payload_plain, 'headers': {'content-type': 'application/json'}},
            ),
            (
                'gzip_proxy_ingest',
                '/api/load/gzip',
                {'content': payload_gzip, 'headers': {'content-type': 'application/json', 'content-encoding': 'gzip'}},
            ),
        ]

        reports: list[_ScenarioReport] = []
        for name, path, kwargs in scenarios:
            report = await _run_load(
                name=name,
                app=app,
                request_path=path,
                request_kwargs=kwargs,
                total_requests=total_requests,
                concurrency=concurrency,
            )
            reports.append(report)

        if _env_bool('MINOW_HTTP_LOAD_PRINT_REPORTS', False):
            _print_reports('main load scenarios', reports)

        assert all(report.errors == 0 for report in reports)
    finally:
        await app.state.proxy_http_client.aclose()
