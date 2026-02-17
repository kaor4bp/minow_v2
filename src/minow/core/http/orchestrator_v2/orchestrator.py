from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import HTTPException
from starlette.background import BackgroundTasks

from minow.core.datapipeline import (
    InboundDataPipeline,
    InboundDataPipelineConfig,
    InboundDataPipelineResult,
    PipelineOutcome,
    SpoolResult,
)
from minow.core.datasets import DatasetStorage
from minow.core.event_log import EventLog, EventLogLevel
from minow.core.http.orchestrator_v2.action_executor import HttpActionExecutorV2
from minow.core.http.orchestrator_v2.context import HttpActionExecutorDeps, ListenEventSink, StateLockSubjectResolver
from minow.core.http.orchestrator_v2.helpers_common import jsonable_dict
from minow.core.http.orchestrator_v2.helpers_io import cleanup_spool, dispatch_listen_event, schedule_or_run
from minow.core.http.orchestrator_v2.helpers_state import default_state_lock_subject
from minow.core.http.orchestrator_v2.models import (
    FinalizeInboundControl,
    HttpActionExecutionInput,
    HttpInboundOrchestrationResult,
    HttpRequestExecutionResult,
    ListenCaptureEvent,
    RuleCompileIssue,
)
from minow.core.http.orchestrator_v2.rule_compiler import CompiledInboundRouteSet, HttpToDataRuleCompiler
from minow.core.http.orchestrator_v2.system_actions import ensure_system_actions
from minow.core.http.routing import RouterEngine
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.document import HttpListenTapSpec, HttpRouteSpec, HttpSchemaSpec
from minow.core.state_machine import StateMachineService


@dataclass(slots=True)
class InboundResolution:
    inbound: HttpInboundOrchestrationResult
    schema: HttpSchemaSpec
    routes_by_id: dict[str, HttpRouteSpec]
    listen_taps_by_id: dict[str, HttpListenTapSpec]


class HttpDataOrchestratorV2:
    def __init__(
        self,
        router: RouterEngine,
        *,
        pipeline_config: InboundDataPipelineConfig | None = None,
        rule_compiler: HttpToDataRuleCompiler | None = None,
        proxy_http_client: httpx.AsyncClient | None = None,
        listen_event_sink: ListenEventSink | None = None,
        dataset_storage: DatasetStorage | None = None,
        state_machine_service: StateMachineService | None = None,
        state_lock_subject_resolver: StateLockSubjectResolver | None = None,
        event_log: EventLog | None = None,
    ) -> None:
        self._router = router
        self._pipeline_config = pipeline_config or InboundDataPipelineConfig()
        self._rule_compiler = rule_compiler or HttpToDataRuleCompiler()
        self._listen_event_sink = listen_event_sink
        self._proxy_http_client = proxy_http_client or httpx.AsyncClient(follow_redirects=False, timeout=30.0)
        self._dataset_storage = dataset_storage
        self._state_machine_service = state_machine_service
        self._state_lock_subject_resolver = state_lock_subject_resolver or default_state_lock_subject
        self._event_log = event_log
        self._inbound_control = FinalizeInboundControl()

        self._executor_deps = HttpActionExecutorDeps(
            proxy_http_client=self._proxy_http_client,
            temp_dir=self._pipeline_config.temp_dir,
            spool_memory_limit_bytes=self._pipeline_config.spool_memory_limit_bytes,
            dataset_storage=self._dataset_storage,
            state_machine_service=self._state_machine_service,
            state_lock_subject_resolver=self._state_lock_subject_resolver,
            event_log=self._event_log,
            emit_listen_capture=self._emit_listen_capture,
        )
        self._executor = HttpActionExecutorV2(self._executor_deps)

    def warmup_routes(self, *, schema: HttpSchemaSpec, snapshot_version: int) -> None:
        routes_by_id = {route.id: route for route in schema.routes}
        self._rule_compiler.warmup(snapshot_version=snapshot_version, routes_by_id=routes_by_id)
        self._executor.warmup_schema(schema=schema)

    async def process_request_body(
        self,
        request: HttpRequest,
        body_stream: AsyncIterable[bytes],
    ) -> HttpInboundOrchestrationResult:
        resolution = await self._resolve_inbound_or_raise(request=request, body_stream=body_stream)
        return resolution.inbound

    async def handle_http_request(
        self,
        *,
        request: HttpRequest,
        body_stream: AsyncIterable[bytes],
        background_tasks: BackgroundTasks | None = None,
    ) -> HttpRequestExecutionResult:
        request_context_id = await self._create_request_context(request)
        await self._log_request_event(
            request_context_id,
            level=EventLogLevel.INFO,
            event='request.received',
            data={'method': request.method.value, 'path': request.path},
        )

        try:
            resolution = await self._resolve_inbound_or_raise(request=request, body_stream=body_stream)
        except HTTPException as exc:
            await self._log_request_event(
                request_context_id,
                level=EventLogLevel.ERROR if exc.status_code >= 500 else EventLogLevel.WARNING,
                event='request.resolve_failed',
                message='failed to prepare inbound pipeline',
                data={'status_code': exc.status_code, 'detail': _http_exception_detail(exc)},
            )
            raise

        inbound = resolution.inbound
        spool = inbound.pipeline.spool

        await self._log_request_event(
            request_context_id,
            level=EventLogLevel.INFO,
            event='routing.completed',
            data={
                'matched_route_ids': list(inbound.pipeline.matched_rule_ids),
                'selected_route_id': inbound.selected_route_id,
                'matched_listen_tap_ids': list(inbound.matched_listen_tap_ids),
            },
        )
        if inbound.selected_route_id is not None:
            await self._log_request_event(
                request_context_id,
                level=EventLogLevel.INFO,
                event='route.selected',
                data={'route_id': inbound.selected_route_id},
            )

        try:
            self._ensure_inbound_pipeline_success(inbound.pipeline)
            self._sync_executor_deps()
            (
                response,
                retained_spool_file_path,
                executed_route_id,
                executed_action,
                executed_upstream_url,
            ) = await self._executor.execute(
                execution=HttpActionExecutionInput(
                    request=request,
                    inbound=inbound,
                    schema=resolution.schema,
                    routes_by_id=resolution.routes_by_id,
                    listen_taps_by_id=resolution.listen_taps_by_id,
                    background_tasks=background_tasks,
                    request_context_id=request_context_id,
                )
            )
        except HTTPException as exc:
            await self._log_request_event(
                request_context_id,
                level=EventLogLevel.ERROR if exc.status_code >= 500 else EventLogLevel.WARNING,
                event='request.execution_failed',
                data={'status_code': exc.status_code, 'detail': _http_exception_detail(exc)},
            )
            await cleanup_spool(spool)
            raise
        except Exception:
            await self._log_request_event(
                request_context_id,
                level=EventLogLevel.ERROR,
                event='request.execution_failed',
                message='unexpected orchestrator error',
            )
            await cleanup_spool(spool)
            raise

        await self._finalize_spool(
            spool=spool,
            retained_spool_file_path=retained_spool_file_path,
            background_tasks=background_tasks,
        )

        await self._log_request_event(
            request_context_id,
            level=EventLogLevel.INFO,
            event='request.completed',
            data={
                'status_code': response.status_code,
                'executed_route_id': executed_route_id,
                'executed_action': executed_action,
            },
        )

        return HttpRequestExecutionResult(
            inbound=inbound,
            response=response,
            retained_spool_file_path=retained_spool_file_path,
            executed_rule_id=executed_route_id,
            executed_action=executed_action,
            executed_upstream_url=executed_upstream_url,
            request_context_id=request_context_id,
        )

    async def _resolve_inbound(
        self,
        *,
        request: HttpRequest,
        body_stream: AsyncIterable[bytes],
    ) -> InboundResolution:
        routing, snapshot = await self._router.route_with_snapshot(request)

        schema = ensure_system_actions(snapshot.rules_schema)
        routes_by_id = {route.id: route for route in schema.routes}
        listen_taps_by_id = {tap.id: tap for tap in schema.listen_taps}

        compiled: CompiledInboundRouteSet = self._rule_compiler.compile(
            routing,
            routes_by_id,
            snapshot_version=snapshot.version,
        )

        pipeline = InboundDataPipeline(
            source=body_stream,
            candidates=compiled.candidates,
            control_client=self._inbound_control,
            content_encoding=_first_header_value(request.headers, 'content-encoding'),
            content_type=_first_header_value(request.headers, 'content-type'),
            config=self._pipeline_config,
        )
        result = await pipeline.run()
        selected_route_id = result.matched_rule_ids[0] if result.matched_rule_ids else None

        inbound = HttpInboundOrchestrationResult(
            routing_snapshot_version=routing.snapshot_version,
            routed_route_ids=[candidate.route_id for candidate in routing.candidates],
            matched_listen_tap_ids=list(routing.listen_tap_ids),
            unsupported_route_ids=compiled.unsupported_route_ids,
            compile_issues=[RuleCompileIssue(route_id=item.route_id, reason=item.reason) for item in compiled.issues],
            selected_route_id=selected_route_id,
            selected_route=routes_by_id.get(selected_route_id) if selected_route_id is not None else None,
            pipeline=result,
        )
        return InboundResolution(
            inbound=inbound,
            schema=schema,
            routes_by_id=routes_by_id,
            listen_taps_by_id=listen_taps_by_id,
        )

    async def _resolve_inbound_or_raise(
        self,
        *,
        request: HttpRequest,
        body_stream: AsyncIterable[bytes],
    ) -> InboundResolution:
        try:
            return await self._resolve_inbound(request=request, body_stream=body_stream)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={'message': 'inbound data preparation failed', 'failure_reason': str(exc)},
            ) from exc

    @staticmethod
    def _ensure_inbound_pipeline_success(pipeline: InboundDataPipelineResult) -> None:
        if pipeline.outcome != PipelineOutcome.FAILED:
            return
        raise HTTPException(
            status_code=422,
            detail={
                'message': 'inbound data pipeline failed',
                'failure_reason': pipeline.failure_reason,
                'parse_error': pipeline.parse_error,
            },
        )

    async def _create_request_context(self, request: HttpRequest) -> str | None:
        if self._event_log is None:
            return None
        try:
            return await self._event_log.create_root_context(
                kind='http_request',
                name=f'{request.method.value} {request.path}',
                metadata={'method': request.method.value, 'path': request.path},
            )
        except Exception:
            return None

    async def _log_request_event(
        self,
        request_context_id: str | None,
        *,
        level: EventLogLevel,
        event: str,
        message: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        if self._event_log is None or request_context_id is None:
            return
        try:
            await self._event_log.append(
                context_id=request_context_id,
                level=level,
                event=event,
                message=message,
                data=jsonable_dict(data),
            )
        except Exception:
            return

    async def _finalize_spool(
        self,
        *,
        spool: SpoolResult,
        retained_spool_file_path: str | None,
        background_tasks: BackgroundTasks | None,
    ) -> None:
        if retained_spool_file_path is not None:
            return
        await schedule_or_run(background_tasks, cleanup_spool, spool)

    async def _emit_listen_capture(
        self,
        *,
        background_tasks: BackgroundTasks | None,
        event: ListenCaptureEvent,
    ) -> None:
        sink = self._listen_event_sink
        if sink is None:
            return
        await schedule_or_run(background_tasks, dispatch_listen_event, sink, event)

    def _sync_executor_deps(self) -> None:
        self._executor_deps.proxy_http_client = self._proxy_http_client
        self._executor_deps.dataset_storage = self._dataset_storage
        self._executor_deps.state_machine_service = self._state_machine_service
        self._executor_deps.event_log = self._event_log


def _first_header_value(headers: dict[str, list[str]], key: str) -> str | None:
    values = headers.get(key)
    if values:
        return values[0]
    return None


def _http_exception_detail(exc: HTTPException) -> Any:
    detail = exc.detail
    if isinstance(detail, (dict, list, str, int, float, bool)) or detail is None:
        return detail
    return str(detail)
