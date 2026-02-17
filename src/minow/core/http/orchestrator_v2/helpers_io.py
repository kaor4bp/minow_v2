from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterable
from pathlib import Path
from typing import Any

import aiofiles
import httpx
from starlette.background import BackgroundTasks

from minow.core.datapipeline import SpoolResult
from minow.core.http.orchestrator_v2.models import ListenCaptureEvent
from minow.core.http.schemas.interaction import HttpRequest

_HOP_BY_HOP_HEADERS = {
    'connection',
    'keep-alive',
    'proxy-authenticate',
    'proxy-authorization',
    'te',
    'trailer',
    'transfer-encoding',
    'upgrade',
}
_PROXY_STRIP_REQUEST_HEADERS = {
    'host',
    'content-length',
    'content-encoding',
}


async def schedule_or_run(background_tasks: BackgroundTasks | None, fn: Any, *args: Any) -> None:
    if background_tasks is None:
        await fn(*args)
        return
    background_tasks.add_task(fn, *args)


async def dispatch_listen_event(sink: Any, event: ListenCaptureEvent) -> None:
    maybe_awaitable = sink(event)
    if hasattr(maybe_awaitable, '__await__'):
        await maybe_awaitable


def spool_file_path_or_none(spool: SpoolResult) -> str | None:
    return str(spool.file_path) if spool.file_path is not None else None


async def ensure_spool_file(spool: SpoolResult, *, temp_dir: str | None) -> None:
    if spool.file_path is not None:
        return

    target_dir = temp_dir or tempfile.gettempdir()
    os.makedirs(target_dir, exist_ok=True)

    fd, path = tempfile.mkstemp(prefix='minow-spool-', suffix='.bin', dir=target_dir)
    os.close(fd)
    try:
        async with aiofiles.open(path, 'wb') as fp:
            await fp.write(spool.in_memory or b'')
    except Exception:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        raise

    spool.file_path = Path(path)
    spool.in_memory = None


async def cleanup_spool(spool: SpoolResult) -> None:
    if spool.file_path is not None:
        try:
            os.remove(spool.file_path)
        except FileNotFoundError:
            pass
    spool.file_path = None
    spool.in_memory = None
    spool.total_bytes = 0


async def iter_spool_chunks(spool: SpoolResult, chunk_size: int = 64 * 1024) -> AsyncIterable[bytes]:
    if spool.in_memory is not None:
        data = spool.in_memory
        for start in range(0, len(data), chunk_size):
            yield data[start : start + chunk_size]
        return

    if spool.file_path is None:
        return

    async with aiofiles.open(spool.file_path, 'rb') as fp:
        while True:
            chunk = await fp.read(chunk_size)
            if not chunk:
                break
            yield chunk


async def iter_spool_chunks_with_cleanup(
    spool: SpoolResult,
    *,
    extra_cleanup: list[SpoolResult] | None = None,
) -> AsyncIterable[bytes]:
    try:
        async for chunk in iter_spool_chunks(spool):
            yield chunk
    finally:
        if extra_cleanup:
            for item in extra_cleanup:
                await cleanup_spool(item)
        await cleanup_spool(spool)


async def iter_upstream_chunks(upstream: httpx.Response, chunk_size: int = 64 * 1024) -> AsyncIterable[bytes]:
    try:
        async for chunk in upstream.aiter_raw(chunk_size=chunk_size):
            if chunk:
                yield chunk
    finally:
        await upstream.aclose()


def proxy_request_headers(request: HttpRequest) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for key, values in request.headers.items():
        lower = key.lower()
        if lower in _HOP_BY_HOP_HEADERS:
            continue
        if lower in _PROXY_STRIP_REQUEST_HEADERS:
            continue
        for value in values:
            result.append((lower, value))
    return result


def proxy_query_params(query_params: dict[str, list[str]]) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for key, values in query_params.items():
        for value in values:
            result.append((key, value))
    return result


def proxy_response_headers(headers: httpx.Headers) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in headers.items():
        lower = key.lower()
        if lower in _HOP_BY_HOP_HEADERS:
            continue
        result[lower] = value
    return result


def build_target_url(target: dict[str, Any]) -> str:
    scheme = str(target.get('scheme') or 'http')
    host = str(target.get('host') or '')
    if not host:
        raise RuntimeError('proxy target host is required (request_modify.set_target.host)')

    port = target.get('port')
    path = str(target.get('path') or '/')
    if not path.startswith('/'):
        path = '/' + path

    authority = f'{host}:{port}' if port is not None else host
    return f'{scheme}://{authority}{path}'


def apply_cors_patch(headers: dict[str, str]) -> None:
    headers['access-control-allow-origin'] = '*'
    headers['access-control-allow-methods'] = 'GET,POST,PUT,PATCH,DELETE,OPTIONS,HEAD'
    headers['access-control-allow-headers'] = '*'
    headers['access-control-expose-headers'] = '*'


def classify_proxy_http_error(exc: httpx.HTTPError) -> str:
    if isinstance(exc, httpx.TimeoutException):
        return 'timeout'
    if isinstance(exc, httpx.ConnectError):
        message = str(exc).lower()
        if 'tls' in message or 'ssl' in message or 'certificate' in message:
            return 'tls_error'
    if isinstance(exc, (httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError, httpx.CloseError)):
        return 'disconnect'
    return 'network_error'


async def build_listen_event(*, rule_id: str, request: HttpRequest, spool: SpoolResult) -> ListenCaptureEvent:
    preview = await spool_preview(spool)
    return ListenCaptureEvent(
        rule_id=rule_id,
        method=request.method.value,
        path=request.path,
        body_size=spool.total_bytes,
        spool_file_path=spool_file_path_or_none(spool),
        body_preview_utf8=preview,
    )


async def spool_preview(spool: SpoolResult, max_bytes: int = 256) -> str | None:
    if spool.total_bytes == 0:
        return None

    if spool.in_memory is not None:
        raw = spool.in_memory[:max_bytes]
    elif spool.file_path is not None:
        async with aiofiles.open(spool.file_path, 'rb') as fp:
            raw = await fp.read(max_bytes)
    else:
        return None

    try:
        return raw.decode('utf-8', errors='replace')
    except Exception:
        return None
