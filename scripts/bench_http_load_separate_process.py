from __future__ import annotations

import asyncio
import gzip
import json
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx


@dataclass(slots=True)
class ScenarioReport:
    name: str
    total_requests: int
    concurrency: int
    elapsed_s: float
    rps: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    errors: int
    main_peak_rss_mb: float = 0.0
    upstream_peak_rss_mb: float = 0.0


def _percentile(sorted_values: list[float], p: float) -> float:
    if not sorted_values:
        return 0.0
    if p <= 0:
        return sorted_values[0]
    if p >= 100:
        return sorted_values[-1]
    idx = int((len(sorted_values) - 1) * (p / 100.0))
    return sorted_values[idx]


async def _run_load(
    *,
    name: str,
    client: httpx.AsyncClient,
    request_path: str,
    request_kwargs: dict[str, Any],
    total_requests: int,
    concurrency: int,
) -> ScenarioReport:
    latencies_ms: list[float] = []
    errors = 0
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(concurrency)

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
    return ScenarioReport(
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


def _read_rss_kb(pid: int) -> int | None:
    if pid <= 0:
        return None
    result = subprocess.run(
        ['ps', '-o', 'rss=', '-p', str(pid)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    raw = result.stdout.strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def _monitor_rss_peaks(
    *,
    main_pid: int,
    upstream_pid: int,
    stop_event: asyncio.Event,
    interval_s: float = 0.1,
) -> tuple[float, float]:
    main_peak_kb = 0
    upstream_peak_kb = 0
    while not stop_event.is_set():
        main_rss = await asyncio.to_thread(_read_rss_kb, main_pid)
        upstream_rss = await asyncio.to_thread(_read_rss_kb, upstream_pid)
        if main_rss is not None and main_rss > main_peak_kb:
            main_peak_kb = main_rss
        if upstream_rss is not None and upstream_rss > upstream_peak_kb:
            upstream_peak_kb = upstream_rss
        await asyncio.sleep(interval_s)
    return main_peak_kb / 1024.0, upstream_peak_kb / 1024.0


async def _wait_http_ready(
    *,
    client: httpx.AsyncClient,
    method: str,
    path: str,
    timeout_s: float = 20.0,
    expected_status: int = 200,
) -> None:
    deadline = time.monotonic() + timeout_s
    last_exc: Exception | None = None
    while time.monotonic() < deadline:
        try:
            if method == 'GET':
                response = await client.get(path)
            else:
                response = await client.post(path, content=b'{}')
            if response.status_code == expected_status:
                return
        except Exception as exc:  # pragma: no cover - transient startup errors
            last_exc = exc
        await asyncio.sleep(0.2)
    raise RuntimeError(f'service is not ready: {method} {path}, last_exc={last_exc}')


def _start_process(
    *,
    module_path: str,
    host: str,
    port: int,
    factory: bool,
    log_path: Path,
) -> subprocess.Popen[str]:
    cmd = [
        sys.executable,
        '-m',
        'uvicorn',
        module_path,
        '--host',
        host,
        '--port',
        str(port),
        '--log-level',
        'warning',
    ]
    if factory:
        cmd.append('--factory')

    env = os.environ.copy()
    existing_pythonpath = env.get('PYTHONPATH', '')
    env['PYTHONPATH'] = f"src{os.pathsep}{existing_pythonpath}" if existing_pythonpath else 'src'

    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = log_path.open('w', encoding='utf-8')
    return subprocess.Popen(
        cmd,
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass
    process.kill()
    process.wait(timeout=5)


def _build_rules_schema(*, upstream_scheme: str, upstream_host: str, upstream_port: int | None) -> dict[str, Any]:
    return {
        'schema_version': 3,
        'routes': [
            {
                'id': 'load_plain',
                'match': {'path': '/api/load/plain', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {
                                'scheme': upstream_scheme,
                                'host': upstream_host,
                                'port': upstream_port,
                                'path': '/upstream/ingest',
                            }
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
                            'set_target': {
                                'scheme': upstream_scheme,
                                'host': upstream_host,
                                'port': upstream_port,
                                'path': '/upstream/ingest',
                            }
                        },
                    }
                ],
            },
            {
                'id': 'load_resp_match',
                'match': {'path': '/api/load/resp-match', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {
                                'scheme': upstream_scheme,
                                'host': upstream_host,
                                'port': upstream_port,
                                'path': '/upstream/resp-match-ok',
                            }
                        },
                        'response_match': {
                            'status_code': {'gte': 200, 'lt': 300},
                            'headers': {'x-origin': 'qa'},
                            'body': {
                                'mode': 'all',
                                'predicates': [{'kind': 'json', 'path': 'result.ok', 'eq': True}],
                            },
                        },
                    },
                    {
                        'do': 'MOCK',
                        'response': {'status_code': 200, 'json': {'fallback': True}},
                    },
                ],
            },
        ],
    }


def _build_scenarios(
    *, payload_plain: bytes, payload_gzip: bytes, payload_small: bytes
) -> list[tuple[str, str, dict[str, Any]]]:
    base = [
        (
            'plain_proxy_ingest',
            '/api/load/plain',
            {'content': payload_plain, 'headers': {'content-type': 'application/json'}},
        ),
        (
            'gzip_proxy_ingest',
            '/api/load/gzip',
            {
                'content': payload_gzip,
                'headers': {'content-type': 'application/json', 'content-encoding': 'gzip'},
            },
        ),
        (
            'response_match',
            '/api/load/resp-match',
            {'content': payload_small, 'headers': {'content-type': 'application/json'}},
        ),
    ]
    return base


async def _configure_main_server(*, client: httpx.AsyncClient, upstream_base: str) -> None:
    parsed = urlsplit(upstream_base)
    upstream_scheme = parsed.scheme or 'http'
    upstream_host = parsed.hostname or '127.0.0.1'
    upstream_port = parsed.port
    schema_payload = _build_rules_schema(
        upstream_scheme=upstream_scheme,
        upstream_host=upstream_host,
        upstream_port=upstream_port,
    )
    replace_response = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema_payload)
    replace_response.raise_for_status()


async def main() -> None:
    total_requests = int(os.getenv('MINOW_HTTP_LOAD_TOTAL_REQUESTS', '2000'))
    concurrency = int(os.getenv('MINOW_HTTP_LOAD_CONCURRENCY', '50'))
    main_port = int(os.getenv('MINOW_MAIN_PORT', '18011'))
    upstream_port = int(os.getenv('MINOW_UPSTREAM_PORT', '18012'))
    host = os.getenv('MINOW_BIND_HOST', '127.0.0.1')

    if total_requests <= 0 or concurrency <= 0:
        raise RuntimeError('MINOW_HTTP_LOAD_TOTAL_REQUESTS and MINOW_HTTP_LOAD_CONCURRENCY must be > 0')

    main_log = Path('/tmp/minow_main_uvicorn.log')
    upstream_log = Path('/tmp/minow_upstream_uvicorn.log')

    upstream_proc = _start_process(
        module_path='minow.server.mock_upstream_app:create_mock_upstream_app',
        host=host,
        port=upstream_port,
        factory=True,
        log_path=upstream_log,
    )
    main_proc = _start_process(
        module_path='main:app',
        host=host,
        port=main_port,
        factory=False,
        log_path=main_log,
    )

    main_base = f'http://{host}:{main_port}'
    upstream_base = f'http://{host}:{upstream_port}'

    try:
        async with httpx.AsyncClient(base_url=upstream_base, timeout=30.0) as upstream_client:
            await _wait_http_ready(client=upstream_client, method='POST', path='/upstream/items')

        async with httpx.AsyncClient(base_url=main_base, timeout=30.0) as main_client:
            await _wait_http_ready(client=main_client, method='GET', path='/minow/admin/health')
            await _configure_main_server(client=main_client, upstream_base=upstream_base)

            payload_plain = json.dumps(
                {'items': [{'id': str(index)} for index in range(200)]},
                separators=(',', ':'),
            ).encode('utf-8')
            payload_gzip = gzip.compress(payload_plain)
            payload_small = b'{}'

            scenarios = _build_scenarios(
                payload_plain=payload_plain, payload_gzip=payload_gzip, payload_small=payload_small
            )

            reports: list[ScenarioReport] = []
            for name, path, kwargs in scenarios:
                stop_event = asyncio.Event()
                monitor_task = asyncio.create_task(
                    _monitor_rss_peaks(
                        main_pid=main_proc.pid,
                        upstream_pid=upstream_proc.pid,
                        stop_event=stop_event,
                    )
                )
                try:
                    report = await _run_load(
                        name=name,
                        client=main_client,
                        request_path=path,
                        request_kwargs=kwargs,
                        total_requests=total_requests,
                        concurrency=concurrency,
                    )
                finally:
                    stop_event.set()
                    main_peak_mb, upstream_peak_mb = await monitor_task
                report.main_peak_rss_mb = main_peak_mb
                report.upstream_peak_rss_mb = upstream_peak_mb
                reports.append(report)

            print('\nHTTP load benchmark (separate processes: load -> minow -> upstream):')
            print(f'  main={main_base} upstream={upstream_base}')
            print(f'  total_requests={total_requests} concurrency={concurrency}')
            for report in reports:
                print(
                    f'  - {report.name}: rps={report.rps:.1f}, '
                    f'p50={report.p50_ms:.2f}ms p95={report.p95_ms:.2f}ms p99={report.p99_ms:.2f}ms, '
                    f'errors={report.errors}/{report.total_requests}, '
                    f'main_peak_rss={report.main_peak_rss_mb:.1f}MB upstream_peak_rss={report.upstream_peak_rss_mb:.1f}MB'
                )

            total_errors = sum(report.errors for report in reports)
            print(f'  total_errors={total_errors}')
    finally:
        _stop_process(main_proc)
        _stop_process(upstream_proc)
        print(f'  main_log={main_log}')
        print(f'  upstream_log={upstream_log}')


if __name__ == '__main__':
    asyncio.run(main())
