from __future__ import annotations

import asyncio
import os
import socket
import time
from collections import deque
from collections.abc import AsyncIterable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import BackgroundTasks, Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from minow.core.datapipeline import InboundDataPipelineConfig
from minow.core.datasets import DatasetNotFoundError, InMemoryDatasetStorage
from minow.core.event_log import BufferedEventLog, DiskCacheEventLog, ValkeyEventLog
from minow.core.http.orchestrator_v2 import HttpDataOrchestratorV2
from minow.core.http.orchestrator_v2 import ListenCaptureEvent as ListenCaptureEventV2
from minow.core.http.orchestrator_v2.system_actions import ensure_system_actions as ensure_system_actions_v2
from minow.core.http.routing import RouterEngine, RuleStorage
from minow.core.http.schemas.interaction import HttpRequest, HttpSocketAddress
from minow.core.http.schemas.interaction.common import HttpMethod, HttpProtocol
from minow.core.http.schemas.routes.document import HttpSchemaSpec
from minow.core.state_machine import DiskCacheStateBackend, StateMachineService
from minow.server.listen_event_store import DiskCacheListenEventStore, ListenEventStore
from minow.server.schema_admin import (
    SchemaAdminError,
    delete_schema_section_item,
    get_schema_section_item,
    get_schema_section_payload,
    merge_schema_patch,
    upsert_schema_section_item,
)


def _dump_rules_schema_for_admin_api(schema: HttpSchemaSpec) -> dict[str, Any]:
    payload = schema.model_dump(mode='json', by_alias=True, exclude_none=True, exclude_defaults=True)
    # Keep stable top-level shape for admin UI, while avoiding null/default noise.
    payload.setdefault('schema_version', schema.schema_version)
    payload.setdefault('settings', {})
    payload.setdefault('datasets', {})
    payload.setdefault('state_machines', {})
    payload.setdefault('mutators', {})
    payload.setdefault('actions_catalog', {})
    payload.setdefault('routes', [])
    payload.setdefault('listen_taps', [])
    return payload


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await app.state.proxy_http_client.aclose()
        await app.state.listen_event_store.close()
        await app.state.event_log.close()
        if app.state.state_machine_service is not None:
            await app.state.state_machine_service.close()

    app = FastAPI(title='Minow v2 MVP Server', lifespan=lifespan)
    admin_ui_dir = Path(__file__).with_name('admin_ui')
    app.mount('/minow/admin/assets', StaticFiles(directory=admin_ui_dir), name='minow-admin-assets')

    storage = RuleStorage()
    router = RouterEngine(storage)
    pipeline_config = InboundDataPipelineConfig()

    app.state.proxy_http_client = _build_proxy_http_client()
    dataset_storage = InMemoryDatasetStorage()
    app.state.dataset_storage = dataset_storage

    listen_event_store: ListenEventStore = DiskCacheListenEventStore(
        '/tmp/minow-listen-events',
        max_events=2000,
        reset_on_start=True,
    )
    app.state.listen_event_store = listen_event_store
    event_log_backend, event_log_backend_kind = _build_event_log_backend()
    app.state.event_log = BufferedEventLog(
        event_log_backend,
        max_queue_size=_env_int('MINOW_EVENT_LOG_QUEUE_SIZE', 20_000, min_value=1),
        drop_when_full=_env_bool('MINOW_EVENT_LOG_DROP_WHEN_FULL', False),
    )
    app.state.event_log_backend_kind = event_log_backend_kind

    state_machine_service: StateMachineService | None = None
    try:
        state_backend = DiskCacheStateBackend('/tmp/minow-state-machine', reset_on_start=True)
        state_machine_service = StateMachineService(backend=state_backend)
    except RuntimeError:
        state_machine_service = None

    async def emit_listen_event(event: ListenCaptureEventV2) -> None:
        await app.state.listen_event_store.append(event)

    orchestrator = HttpDataOrchestratorV2(
        router,
        pipeline_config=pipeline_config,
        proxy_http_client=app.state.proxy_http_client,
        listen_event_sink=emit_listen_event,
        dataset_storage=dataset_storage,
        state_machine_service=state_machine_service,
        event_log=app.state.event_log,
    )

    app.state.rule_storage = storage
    app.state.router_engine = router
    app.state.http_orchestrator = orchestrator
    app.state.state_machine_service = state_machine_service
    app.state.traffic_request_events = deque(maxlen=2000)
    app.state.traffic_proxy_events = deque(maxlen=2000)
    app.state.traffic_events_lock = asyncio.Lock()

    @app.get('/minow/admin/health')
    async def health() -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        return {
            'status': 'ok',
            'orchestrator': 'v2',
            'event_log_backend': app.state.event_log_backend_kind,
            'rules_version': snapshot.version,
            'routes_count': len(snapshot.rules_schema.routes),
            'listen_taps_count': len(snapshot.rules_schema.listen_taps),
        }

    @app.get('/minow/admin/ui', response_class=HTMLResponse)
    async def admin_ui() -> str:
        ui_path = admin_ui_dir / 'index.html'
        return ui_path.read_text(encoding='utf-8')

    @app.get('/minow/admin/rules/version')
    async def rules_version() -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        schema = snapshot.rules_schema
        return {
            'version': snapshot.version,
            'routes_count': len(schema.routes),
            'listen_taps_count': len(schema.listen_taps),
            'actions_catalog_count': len(schema.actions_catalog),
            'datasets_count': len(schema.datasets),
            'mutators_count': len(schema.mutators),
            'state_machines_count': len(schema.state_machines),
        }

    @app.get('/minow/admin/rules')
    async def get_rules_schema() -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        schema = ensure_system_actions_v2(snapshot.rules_schema)
        return {
            'version': snapshot.version,
            'schema': _dump_rules_schema_for_admin_api(schema),
        }

    @app.post('/minow/admin/rules/replace')
    async def replace_rules_schema(
        version: int,
        schema_patch: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        try:
            next_schema = merge_schema_patch(
                current_schema=snapshot.rules_schema,
                patch_payload=schema_patch,
            )
        except SchemaAdminError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid schema patch', 'reason': str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid schema patch', 'reason': str(exc)}
            ) from exc

        snapshot = await storage.replace_schema(schema=next_schema, version=version)
        _register_state_machines(app, next_schema)
        _warmup_orchestrator_routes(app=app, schema=next_schema, snapshot_version=snapshot.version)
        return {
            'status': 'ok',
            'version': snapshot.version,
            'routes_count': len(snapshot.rules_schema.routes),
            'listen_taps_count': len(snapshot.rules_schema.listen_taps),
        }

    @app.post('/minow/admin/rules/append-route')
    async def append_route(route: dict[str, Any] = Body(...)) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        try:
            next_schema, route_id = upsert_schema_section_item(
                current_schema=snapshot.rules_schema,
                section='routes',
                payload=route,
            )
        except SchemaAdminError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid route payload', 'reason': str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid route payload', 'reason': str(exc)}
            ) from exc
        next_snapshot = await storage.replace_schema(schema=next_schema, version=snapshot.version + 1)
        _register_state_machines(app, next_schema)
        _warmup_orchestrator_routes(app=app, schema=next_schema, snapshot_version=next_snapshot.version)
        return {
            'status': 'ok',
            'version': next_snapshot.version,
            'routes_count': len(next_snapshot.rules_schema.routes),
            'appended_route_id': route_id,
        }

    @app.post('/minow/admin/rules/append-listen-tap')
    async def append_listen_tap(tap: dict[str, Any] = Body(...)) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        try:
            next_schema, tap_id = upsert_schema_section_item(
                current_schema=snapshot.rules_schema,
                section='listen_taps',
                payload=tap,
            )
        except SchemaAdminError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid listen tap payload', 'reason': str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid listen tap payload', 'reason': str(exc)}
            ) from exc
        next_snapshot = await storage.replace_schema(schema=next_schema, version=snapshot.version + 1)
        _register_state_machines(app, next_schema)
        _warmup_orchestrator_routes(app=app, schema=next_schema, snapshot_version=next_snapshot.version)
        return {
            'status': 'ok',
            'version': next_snapshot.version,
            'listen_taps_count': len(next_snapshot.rules_schema.listen_taps),
            'appended_listen_tap_id': tap_id,
        }

    @app.get('/minow/admin/schema/{section}')
    async def get_schema_section(section: str) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        schema = ensure_system_actions_v2(snapshot.rules_schema)
        try:
            payload = get_schema_section_payload(schema=schema, section=section)
        except SchemaAdminError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            'version': snapshot.version,
            **payload,
        }

    @app.get('/minow/admin/schema/{section}/{item_id}')
    async def get_schema_section_entry(section: str, item_id: str) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        schema = ensure_system_actions_v2(snapshot.rules_schema)
        try:
            item = get_schema_section_item(schema=schema, section=section, item_id=item_id)
        except SchemaAdminError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if item is None:
            raise HTTPException(status_code=404, detail='schema entry not found')
        return {
            'version': snapshot.version,
            'section': section,
            'id': item_id,
            'item': item,
        }

    @app.post('/minow/admin/schema/{section}')
    async def create_schema_section_entry(
        section: str,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        try:
            next_schema, resolved_id = upsert_schema_section_item(
                current_schema=snapshot.rules_schema,
                section=section,
                payload=payload,
            )
        except SchemaAdminError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid schema entry', 'reason': str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid schema entry', 'reason': str(exc)}
            ) from exc

        next_snapshot = await storage.replace_schema(schema=next_schema, version=snapshot.version + 1)
        _register_state_machines(app, next_schema)
        _warmup_orchestrator_routes(app=app, schema=next_schema, snapshot_version=next_snapshot.version)
        return {
            'status': 'ok',
            'version': next_snapshot.version,
            'section': section,
            'id': resolved_id,
        }

    @app.put('/minow/admin/schema/{section}/{item_id}')
    async def put_schema_section_entry(
        section: str,
        item_id: str,
        payload: dict[str, Any] = Body(...),
    ) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        try:
            next_schema, resolved_id = upsert_schema_section_item(
                current_schema=snapshot.rules_schema,
                section=section,
                payload=payload,
                item_id=item_id,
            )
        except SchemaAdminError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid schema entry', 'reason': str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid schema entry', 'reason': str(exc)}
            ) from exc

        next_snapshot = await storage.replace_schema(schema=next_schema, version=snapshot.version + 1)
        _register_state_machines(app, next_schema)
        _warmup_orchestrator_routes(app=app, schema=next_schema, snapshot_version=next_snapshot.version)
        return {
            'status': 'ok',
            'version': next_snapshot.version,
            'section': section,
            'id': resolved_id,
        }

    @app.delete('/minow/admin/schema/{section}/{item_id}')
    async def delete_schema_section_entry(section: str, item_id: str) -> dict[str, Any]:
        snapshot = await storage.get_snapshot()
        try:
            next_schema, deleted, protected = delete_schema_section_item(
                current_schema=snapshot.rules_schema,
                section=section,
                item_id=item_id,
            )
        except SchemaAdminError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid delete request', 'reason': str(exc)}
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail={'message': 'invalid delete request', 'reason': str(exc)}
            ) from exc

        if deleted:
            next_snapshot = await storage.replace_schema(schema=next_schema, version=snapshot.version + 1)
            _register_state_machines(app, next_schema)
            _warmup_orchestrator_routes(app=app, schema=next_schema, snapshot_version=next_snapshot.version)
            version = next_snapshot.version
        else:
            version = snapshot.version

        return {
            'status': 'ok',
            'version': version,
            'section': section,
            'id': item_id,
            'deleted': deleted,
            'protected': protected,
        }

    @app.put('/minow/admin/datasets/{dataset_id}')
    async def put_dataset(dataset_id: str, payload: dict[str, object]) -> dict[str, Any]:
        await dataset_storage.upsert_dataset(dataset_id, payload)
        return {
            'status': 'ok',
            'dataset_id': dataset_id,
            'size': len(payload),
        }

    @app.get('/minow/admin/datasets/{dataset_id}')
    async def get_dataset(dataset_id: str) -> dict[str, Any]:
        try:
            payload = await dataset_storage.get_dataset(dataset_id)
        except DatasetNotFoundError as exc:
            raise HTTPException(status_code=404, detail='dataset not found') from exc

        if payload is None:
            raise HTTPException(status_code=404, detail='dataset not found')
        return {
            'dataset_id': dataset_id,
            'size': len(payload),
            'data': payload,
        }

    @app.get('/minow/admin/datasets')
    async def list_datasets() -> dict[str, Any]:
        dataset_ids = await dataset_storage.list_datasets()
        return {
            'count': len(dataset_ids),
            'dataset_ids': dataset_ids,
        }

    @app.delete('/minow/admin/datasets/{dataset_id}')
    async def delete_dataset(dataset_id: str) -> dict[str, Any]:
        deleted = await dataset_storage.delete_dataset(dataset_id)
        return {
            'status': 'ok',
            'dataset_id': dataset_id,
            'deleted': deleted,
        }

    @app.get('/minow/admin/listen-events')
    async def get_listen_events(limit: int = 100) -> dict[str, Any]:
        if limit <= 0:
            raise HTTPException(status_code=400, detail='limit must be > 0')
        events = await app.state.listen_event_store.recent(limit)
        return {
            'count': len(events),
            'events': [
                {
                    'rule_id': event.rule_id,
                    'method': event.method,
                    'path': event.path,
                    'body_size': event.body_size,
                    'spool_file_path': event.spool_file_path,
                    'body_preview_utf8': event.body_preview_utf8,
                }
                for event in events
            ],
        }

    @app.get('/minow/admin/traffic-events')
    async def get_traffic_events(request_limit: int = 50, proxy_limit: int = 50) -> dict[str, Any]:
        if request_limit <= 0 or proxy_limit <= 0:
            raise HTTPException(status_code=400, detail='request_limit and proxy_limit must be > 0')
        async with app.state.traffic_events_lock:
            request_events = list(app.state.traffic_request_events)[-request_limit:]
            proxy_events = list(app.state.traffic_proxy_events)[-proxy_limit:]
        return {
            'request_count': len(request_events),
            'proxy_count': len(proxy_events),
            'request_events': request_events,
            'proxy_events': proxy_events,
        }

    @app.get('/minow/admin/event-logs')
    async def get_event_logs(limit: int = 30) -> dict[str, Any]:
        if limit <= 0:
            raise HTTPException(status_code=400, detail='limit must be > 0')
        traces = await app.state.event_log.recent_traces(limit=limit)
        return {
            'count': len(traces),
            'traces': [trace.to_dict() for trace in traces],
        }

    @app.get('/minow/admin/event-logs/stats')
    async def get_event_logs_stats() -> dict[str, Any]:
        event_log = app.state.event_log
        stats_getter = getattr(event_log, 'stats', None)
        if callable(stats_getter):
            return {'stats': stats_getter()}
        return {
            'stats': {
                'kind': type(event_log).__name__,
            }
        }

    @app.get('/minow/admin/event-logs/{context_id}')
    async def get_event_log_subtree(context_id: str) -> dict[str, Any]:
        subtree = await app.state.event_log.get_subtree(context_id=context_id)
        if subtree is None:
            raise HTTPException(status_code=404, detail='event context not found')
        return {
            'context_id': context_id,
            'trace': subtree.to_dict(),
        }

    @app.api_route(
        '/{full_path:path}',
        methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'],
    )
    async def route_request(full_path: str, request: Request, background_tasks: BackgroundTasks) -> Response:
        http_request = _build_http_request(request=request, full_path=full_path)
        started_at = time.perf_counter()
        execution = None
        status_code = 500
        error_message: str | None = None
        try:
            execution = await orchestrator.handle_http_request(
                request=http_request,
                body_stream=_request_body_stream(request),
                background_tasks=background_tasks,
            )
            status_code = execution.response.status_code
            return execution.response
        except HTTPException as exc:
            status_code = exc.status_code
            error_message = str(exc.detail)
            raise
        except Exception as exc:  # pragma: no cover - defensive telemetry path
            status_code = 500
            error_message = str(exc)
            raise
        finally:
            duration_ms = round((time.perf_counter() - started_at) * 1000.0, 3)
            event = {
                'timestamp_utc': datetime.now(timezone.utc).isoformat(),
                'method': request.method,
                'path': '/' + full_path,
                'query_string': request.url.query,
                'status_code': status_code,
                'duration_ms': duration_ms,
                'client_host': request.client.host if request.client is not None else None,
                'matched_route_ids': list(execution.inbound.pipeline.matched_rule_ids) if execution is not None else [],
                'selected_route_id': execution.inbound.selected_route_id if execution is not None else None,
                'executed_route_id': execution.executed_rule_id if execution is not None else None,
                'executed_action': execution.executed_action if execution is not None else None,
                'request_context_id': execution.request_context_id if execution is not None else None,
                'error': error_message,
            }
            async with app.state.traffic_events_lock:
                app.state.traffic_request_events.append(event)
                if execution is not None and execution.executed_action == 'PROXY':
                    proxy_event = dict(event)
                    proxy_event['upstream_url'] = execution.executed_upstream_url
                    app.state.traffic_proxy_events.append(proxy_event)

    return app


def _register_state_machines(app: FastAPI, schema: HttpSchemaSpec) -> None:
    service: StateMachineService | None = app.state.state_machine_service
    if service is None:
        return
    if not schema.state_machines:
        return
    service.register_machines(schema.state_machines)


def _warmup_orchestrator_routes(*, app: FastAPI, schema: HttpSchemaSpec, snapshot_version: int) -> None:
    orchestrator = getattr(app.state, 'http_orchestrator', None)
    if orchestrator is None:
        return
    warmup = getattr(orchestrator, 'warmup_routes', None)
    if not callable(warmup):
        return
    try:
        warmup(schema=schema, snapshot_version=snapshot_version)
    except Exception:
        return


def _build_proxy_http_client() -> httpx.AsyncClient:
    max_connections = _env_int('MINOW_PROXY_MAX_CONNECTIONS', 1000, min_value=1)
    max_keepalive_connections = _env_int('MINOW_PROXY_MAX_KEEPALIVE_CONNECTIONS', 200, min_value=1)
    keepalive_expiry_seconds = _env_optional_float(
        'MINOW_PROXY_KEEPALIVE_EXPIRY_SECONDS', default=20.0, min_value=0.001
    )

    connect_timeout_s = _env_optional_float('MINOW_PROXY_TIMEOUT_CONNECT_SECONDS', default=5.0, min_value=0.001)
    read_timeout_s = _env_optional_float('MINOW_PROXY_TIMEOUT_READ_SECONDS', default=30.0, min_value=0.001)
    write_timeout_s = _env_optional_float('MINOW_PROXY_TIMEOUT_WRITE_SECONDS', default=30.0, min_value=0.001)
    pool_timeout_s = _env_optional_float('MINOW_PROXY_TIMEOUT_POOL_SECONDS', default=30.0, min_value=0.001)

    limits = httpx.Limits(
        max_connections=max_connections,
        max_keepalive_connections=max_keepalive_connections,
        keepalive_expiry=keepalive_expiry_seconds,
    )
    timeout = httpx.Timeout(
        connect=connect_timeout_s,
        read=read_timeout_s,
        write=write_timeout_s,
        pool=pool_timeout_s,
    )
    return httpx.AsyncClient(
        follow_redirects=False,
        limits=limits,
        timeout=timeout,
    )


def _build_event_log_backend() -> tuple[DiskCacheEventLog | ValkeyEventLog, str]:
    backend = _env_str('MINOW_EVENT_LOG_BACKEND', 'valkey').strip().lower()
    if backend not in {'valkey', 'diskcache'}:
        raise ValueError('MINOW_EVENT_LOG_BACKEND must be valkey or diskcache')

    max_traces = _env_int('MINOW_EVENT_LOG_MAX_TRACES', 2_000, min_value=1)
    max_events_per_context = _env_int('MINOW_EVENT_LOG_MAX_EVENTS_PER_CONTEXT', 200, min_value=1)

    if backend == 'valkey':
        host = _env_str('MINOW_EVENT_LOG_VALKEY_HOST', '127.0.0.1')
        port = _env_int('MINOW_EVENT_LOG_VALKEY_PORT', 6379, min_value=1)
        db = _env_int('MINOW_EVENT_LOG_VALKEY_DB', 0, min_value=0)
        password = os.getenv('MINOW_EVENT_LOG_VALKEY_PASSWORD')
        namespace = _env_str('MINOW_EVENT_LOG_VALKEY_NAMESPACE', 'minow:event-log')
        context_ttl_seconds = _env_optional_int('MINOW_EVENT_LOG_VALKEY_CONTEXT_TTL_SECONDS', default=3600, min_value=1)

        if _tcp_reachable(host=host, port=port, timeout_seconds=0.2):
            return (
                ValkeyEventLog(
                    host=host,
                    port=port,
                    db=db,
                    password=password,
                    namespace=namespace,
                    max_traces=max_traces,
                    max_events_per_context=max_events_per_context,
                    context_ttl_seconds=context_ttl_seconds,
                ),
                'valkey',
            )

        fallback_enabled = _env_bool('MINOW_EVENT_LOG_VALKEY_FALLBACK_TO_DISKCACHE', True)
        if not fallback_enabled:
            raise RuntimeError(f'valkey is unreachable at {host}:{port}')

    return (
        DiskCacheEventLog(
            '/tmp/minow-event-log',
            max_traces=max_traces,
            max_events_per_context=max_events_per_context,
            reset_on_start=True,
        ),
        'diskcache',
    )


def _tcp_reachable(*, host: str, port: int, timeout_seconds: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout_seconds):
            return True
    except OSError:
        return False


def _build_http_request(*, request: Request, full_path: str) -> HttpRequest:
    if request.method not in HttpMethod.__members__:
        raise HTTPException(status_code=400, detail=f'unsupported method: {request.method}')

    scheme = request.url.scheme.upper()
    if scheme in HttpProtocol.__members__:
        protocol = HttpProtocol[scheme]
    else:
        protocol = HttpProtocol.HTTP

    headers: dict[str, list[str]] = {}
    for key in request.headers.keys():
        headers[key] = request.headers.getlist(key)

    query_params: dict[str, list[str]] = {}
    for key, value in request.query_params.multi_items():
        query_params.setdefault(key, []).append(value)

    return HttpRequest(
        path='/' + full_path,
        socket_address=HttpSocketAddress(
            host=request.url.hostname or 'localhost',
            port=request.url.port,
            scheme=protocol,
        ),
        method=HttpMethod[request.method],
        headers=headers,
        query_params=query_params,
        body=None,
    )


async def _request_body_stream(request: Request) -> AsyncIterable[bytes]:
    async for chunk in request.stream():
        if chunk:
            yield chunk


def _env_int(name: str, default: int, *, min_value: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == '':
        value = default
    else:
        value = int(raw)
    if value < min_value:
        raise ValueError(f'{name} must be >= {min_value}')
    return value


def _env_optional_int(name: str, *, default: int | None, min_value: int) -> int | None:
    raw = os.getenv(name)
    if raw is None or raw == '':
        value = default
    else:
        value = int(raw)
    if value is None:
        return None
    if value < min_value:
        raise ValueError(f'{name} must be >= {min_value}')
    return value


def _env_optional_float(name: str, *, default: float | None, min_value: float) -> float | None:
    raw = os.getenv(name)
    if raw is None or raw == '':
        value = default
    else:
        value = float(raw)
    if value is None:
        return None
    if value < min_value:
        raise ValueError(f'{name} must be >= {min_value}')
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == '':
        return default
    normalized = raw.strip().lower()
    if normalized in {'1', 'true', 'yes', 'on'}:
        return True
    if normalized in {'0', 'false', 'no', 'off'}:
        return False
    raise ValueError(f'{name} must be a boolean literal')


def _env_str(name: str, default: str) -> str:
    raw = os.getenv(name)
    if raw is None or raw == '':
        return default
    return raw
