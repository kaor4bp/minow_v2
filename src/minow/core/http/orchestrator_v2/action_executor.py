from __future__ import annotations

import json
from collections.abc import AsyncIterable
from typing import Any

import httpx
from fastapi import Response
from starlette.responses import StreamingResponse

from minow.core.datapipeline import (
    InboundCandidate,
    InboundDataPipeline,
    InboundDataPipelineConfig,
    PipelineOutcome,
    SpoolResult,
)
from minow.core.datapipeline.facade import GLOBAL_RUST_DATAPIPELINE_FACADE
from minow.core.event_log import EventLogLevel
from minow.core.http.orchestrator_v2.context import HttpActionExecutorDeps
from minow.core.http.orchestrator_v2.helpers_common import (
    apply_request_mutator,
    apply_response_mutator,
    apply_variable_casts,
    extract_route_bindings,
    jsonable_dict,
    remove_header_dict,
    resolve_event_action,
    resolve_mock_response,
    resolve_request_mutator,
    resolve_response_mutator,
    resolve_route_action,
)
from minow.core.http.orchestrator_v2.helpers_dataset import lookup_dataset_binding
from minow.core.http.orchestrator_v2.helpers_io import (
    apply_cors_patch,
    build_listen_event,
    build_target_url,
    classify_proxy_http_error,
    cleanup_spool,
    ensure_spool_file,
    iter_spool_chunks,
    iter_spool_chunks_with_cleanup,
    iter_upstream_chunks,
    proxy_query_params,
    proxy_request_headers,
    proxy_response_headers,
    spool_file_path_or_none,
)
from minow.core.http.orchestrator_v2.helpers_matching import (
    compile_response_body_candidate,
    match_response_header,
    match_status_code,
)
from minow.core.http.orchestrator_v2.helpers_state import acquire_state_lock, release_state_lock, transition_state
from minow.core.http.orchestrator_v2.models import (
    ActionExecutionResult,
    ActionFailSignal,
    ActionSkipSignal,
    FinalizeInboundControl,
    HttpActionExecutionInput,
    MockResponsePayload,
    RouteExecutionContext,
)
from minow.core.http.orchestrator_v2.system_actions import (
    SYSTEM_ACTION_ALL_ROUTES_FAILED_ID,
    SYSTEM_ACTION_NO_ROUTE_ID,
    SYSTEM_COMMAND_DROP_REQUEST,
    SYSTEM_COMMAND_SKIP,
)
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.actions import (
    ActionHandlerSpec,
    ActionSpec,
    MockActionSpec,
    ProxyActionSpec,
    RedirectActionSpec,
)
from minow.core.http.schemas.routes.document import HttpRouteSpec, HttpSchemaSpec


class HttpActionExecutorV2:
    def __init__(self, deps: HttpActionExecutorDeps) -> None:
        self._deps = deps
        self._inline_machine_ids: dict[int, str] = {}
        self._response_body_candidate_cache: dict[int, InboundCandidate | str] = {}

    def warmup_schema(self, *, schema: HttpSchemaSpec) -> None:
        self._response_body_candidate_cache.clear()
        visited: set[str] = set()

        for action in schema.actions_catalog.values():
            self._warmup_action(action=action, schema=schema, visited=visited)

        for route in schema.routes:
            for entry in route.actions:
                action = resolve_route_action(entry=entry, catalog=schema.actions_catalog)
                if action is not None:
                    self._warmup_action(action=action, schema=schema, visited=visited)
            if route.on_no_actions is not None:
                self._warmup_handler(handler=route.on_no_actions, schema=schema, visited=visited)

    async def execute(
        self,
        *,
        execution: HttpActionExecutionInput,
    ) -> tuple[Response, str | None, str | None, str | None, str | None]:
        request = execution.request
        inbound = execution.inbound
        schema = execution.schema
        routes_by_id = execution.routes_by_id
        listen_taps_by_id = execution.listen_taps_by_id

        retained_spool_path: str | None = None
        had_listen = False
        execution_failures: list[dict[str, str]] = []

        for tap_id in inbound.matched_listen_tap_ids:
            tap = listen_taps_by_id.get(tap_id)
            if tap is None:
                continue
            had_listen = True
            await self._log_event(
                execution.request_context_id,
                level=EventLogLevel.DEBUG,
                event='listen.matched',
                data={'listen_tap_id': tap.id},
            )
            if tap.capture.request_body and inbound.pipeline.spool.total_bytes > 0:
                await ensure_spool_file(inbound.pipeline.spool, temp_dir=self._deps.temp_dir)
                retained_spool_path = spool_file_path_or_none(inbound.pipeline.spool)

            await self._deps.emit_listen_capture(
                background_tasks=execution.background_tasks,
                event=await build_listen_event(
                    rule_id=tap.id,
                    request=request,
                    spool=inbound.pipeline.spool if tap.capture.request_body else SpoolResult(total_bytes=0),
                ),
            )

        for route_id in inbound.pipeline.matched_rule_ids:
            route = routes_by_id.get(route_id)
            route_context_id = await self._create_child_context(
                execution.request_context_id,
                kind='route',
                name=f'route:{route_id}',
                metadata={'route_id': route_id},
            )

            if route is None:
                execution_failures.append(
                    {'route_id': route_id, 'reason': 'matched route not found in routed snapshot'}
                )
                await self._log_event(
                    route_context_id or execution.request_context_id,
                    level=EventLogLevel.ERROR,
                    event='route.missing',
                    data={'route_id': route_id},
                )
                continue

            try:
                route_result = await self._execute_route(
                    route=route,
                    request=request,
                    spool=inbound.pipeline.spool,
                    schema=schema,
                    route_context_id=route_context_id,
                )
            except ActionFailSignal as exc:
                execution_failures.append({'route_id': route_id, 'reason': str(exc)})
                await self._log_event(
                    route_context_id or execution.request_context_id,
                    level=EventLogLevel.ERROR,
                    event='route.failed',
                    message=str(exc),
                    data={'route_id': route_id},
                )
                continue

            if route_result.status == 'success' and route_result.response is not None:
                await self._log_event(
                    route_context_id or execution.request_context_id,
                    level=EventLogLevel.INFO,
                    event='route.succeeded',
                    data={'route_id': route_id, 'action': route_result.action_name},
                )
                return (
                    route_result.response,
                    retained_spool_path,
                    route_id,
                    route_result.action_name,
                    route_result.upstream_url,
                )

            if route_result.status == 'failed':
                execution_failures.append({'route_id': route_id, 'reason': route_result.reason or 'route failed'})
                await self._log_event(
                    route_context_id or execution.request_context_id,
                    level=EventLogLevel.WARNING,
                    event='route.failed',
                    message=route_result.reason,
                    data={'route_id': route_id},
                )

        if had_listen and not execution_failures:
            return Response(status_code=204), retained_spool_path, None, 'LISTEN', None

        if execution_failures:
            return await self._execute_system_fallback(
                schema=schema,
                action_id=SYSTEM_ACTION_ALL_ROUTES_FAILED_ID,
                retained_spool_file_path=retained_spool_path,
                request_context_id=execution.request_context_id,
                meta={
                    'matched_route_ids': inbound.pipeline.matched_rule_ids,
                    'execution_failures': execution_failures,
                },
            )

        return await self._execute_system_fallback(
            schema=schema,
            action_id=SYSTEM_ACTION_NO_ROUTE_ID,
            retained_spool_file_path=retained_spool_path,
            request_context_id=execution.request_context_id,
            meta={
                'matched_route_ids': inbound.pipeline.matched_rule_ids,
                'routed_route_ids': inbound.routed_route_ids,
                'unsupported_route_ids': inbound.unsupported_route_ids,
                'compile_issues': [
                    {'route_id': issue.route_id, 'reason': issue.reason} for issue in inbound.compile_issues
                ],
            },
        )

    async def _execute_system_fallback(
        self,
        *,
        schema: HttpSchemaSpec,
        action_id: str,
        retained_spool_file_path: str | None,
        request_context_id: str | None,
        meta: dict[str, Any],
    ) -> tuple[Response, str | None, str | None, str | None, str | None]:
        action = schema.actions_catalog.get(action_id)
        if isinstance(action, MockActionSpec):
            payload = resolve_mock_response(action.response, {'meta': meta})
            await self._log_event(
                request_context_id,
                level=EventLogLevel.WARNING,
                event='system.fallback_applied',
                data={'action_id': action_id, 'status_code': payload.status_code},
            )
            return (
                Response(content=payload.body, status_code=payload.status_code, headers=payload.headers),
                retained_spool_file_path,
                None,
                action.id or action_id,
                None,
            )

        status_code = 502 if action_id == SYSTEM_ACTION_ALL_ROUTES_FAILED_ID else 404
        body = json.dumps({'error': action_id, 'meta': meta}, ensure_ascii=False).encode('utf-8')
        await self._log_event(
            request_context_id,
            level=EventLogLevel.ERROR,
            event='system.fallback_invalid_action',
            data={'action_id': action_id},
        )
        return (
            Response(
                content=body, status_code=status_code, headers={'content-type': 'application/json; charset=utf-8'}
            ),
            retained_spool_file_path,
            None,
            action_id,
            None,
        )

    async def _execute_route(
        self,
        *,
        route: HttpRouteSpec,
        request: HttpRequest,
        spool: SpoolResult,
        schema: HttpSchemaSpec,
        route_context_id: str | None,
    ) -> ActionExecutionResult:
        bindings = extract_route_bindings(route=route, request=request)
        bindings = apply_variable_casts(bindings=bindings, route=route)

        context = RouteExecutionContext(
            request=request,
            route=route,
            schema=schema,
            bindings=bindings,
            catalog=schema.actions_catalog,
        )

        skip_reasons: list[dict[str, str]] = []

        for index, entry in enumerate(route.actions):
            action = resolve_route_action(entry=entry, catalog=context.catalog)
            if action is None:
                skip_reasons.append({'action': f'[{index}]', 'reason': 'action ref not found'})
                await self._log_event(
                    route_context_id,
                    level=EventLogLevel.WARNING,
                    event='action.missing',
                    data={'index': index},
                )
                continue

            action_name = action.id or f'{action.do}[{index}]'
            action_event_context_id = await self._create_child_context(
                route_context_id,
                kind='action',
                name=action_name,
                metadata={'action': action.do, 'index': index},
            )
            await self._log_event(
                action_event_context_id or route_context_id,
                level=EventLogLevel.INFO,
                event='action.started',
                data={'action': action.do, 'action_id': action.id},
            )

            result = await self._execute_action(
                action=action,
                action_context_id=f'{route.id}:{index}',
                context=context,
                spool=spool,
                call_stack=set(),
                event_context_id=action_event_context_id,
            )

            if result.status == 'success':
                await self._log_event(
                    action_event_context_id or route_context_id,
                    level=EventLogLevel.INFO,
                    event='action.succeeded',
                    data={'action': result.action_name, 'upstream_url': result.upstream_url},
                )
                return result

            if result.status == 'failed':
                await self._log_event(
                    action_event_context_id or route_context_id,
                    level=EventLogLevel.ERROR,
                    event='action.failed',
                    message=result.reason,
                    data={'action': action.do},
                )
                return result

            skip_reasons.append({'action': action.id or f'[{index}]', 'reason': result.reason or 'skipped'})
            await self._log_event(
                action_event_context_id or route_context_id,
                level=EventLogLevel.WARNING,
                event='action.skipped',
                message=result.reason,
                data={'action': action.do},
            )

        if route.on_no_actions is not None:
            await self._log_event(
                route_context_id,
                level=EventLogLevel.WARNING,
                event='route.on_no_actions.started',
                data={'handler': self._handler_name(route.on_no_actions)},
            )
            on_no_actions_result = await self._execute_action_handler(
                handler=route.on_no_actions,
                action_context_id=f'{route.id}:on_no_actions',
                context=context,
                spool=spool,
                call_stack=set(),
                parent_event_context_id=route_context_id,
                extra_template_context={
                    'meta': {
                        'route_id': route.id,
                        'skip_reasons': skip_reasons,
                    }
                },
            )
            if on_no_actions_result.status != 'skip':
                return on_no_actions_result

        detail = 'all actions skipped or mismatched'
        if skip_reasons:
            detail = f'{detail}: {json.dumps(skip_reasons, ensure_ascii=False)}'
        return ActionExecutionResult(status='failed', reason=detail)

    async def _execute_action(
        self,
        *,
        action: ActionSpec,
        action_context_id: str,
        context: RouteExecutionContext,
        spool: SpoolResult,
        call_stack: set[str],
        event_context_id: str | None,
        template_context_extra: dict[str, Any] | None = None,
    ) -> ActionExecutionResult:
        stack_key = action.id or action_context_id
        if stack_key in call_stack:
            return ActionExecutionResult(status='failed', reason=f'action recursion detected: {stack_key}')

        next_stack = set(call_stack)
        next_stack.add(stack_key)

        if isinstance(action, RedirectActionSpec):
            return ActionExecutionResult(
                status='success',
                response=Response(content=b'', status_code=action.status_code, headers={'location': action.url}),
                action_name=action.do,
            )

        if isinstance(action, MockActionSpec):
            payload = await self._build_mock_payload(
                action=action,
                context=context,
                template_context_extra=template_context_extra,
            )
            if payload is None:
                return ActionExecutionResult(status='skip', reason='mock dataset miss with skip_step')
            status_code = payload.status_code
            headers = dict(payload.headers)
            body = payload.body
            if action.response_modify is not None:
                response_mutator = resolve_response_mutator(
                    entry=action.response_modify, mutators=context.schema.mutators
                )
                status_code, body_ops = apply_response_mutator(
                    mutator=response_mutator,
                    headers=headers,
                    status_code=status_code,
                    bindings=context.bindings,
                )
                if body_ops is not None:
                    body = await GLOBAL_RUST_DATAPIPELINE_FACADE.mutate_json_body(
                        spool=SpoolResult(total_bytes=len(body), in_memory=body),
                        body_ops=body_ops,
                        content_type=headers.get('content-type'),
                        output_content_encoding=headers.get('content-encoding'),
                        spool_memory_limit_bytes=self._deps.spool_memory_limit_bytes,
                        temp_dir=self._deps.temp_dir,
                        rust_push_timeout_ms=30_000,
                        max_body_bytes=None,
                    )
                    remove_header_dict(headers, 'content-length')
                    headers['content-length'] = str(len(body))
            return ActionExecutionResult(
                status='success',
                response=Response(content=body, status_code=status_code, headers=headers),
                action_name=action.do,
            )

        if isinstance(action, ProxyActionSpec):
            return await self._execute_proxy_action(
                action=action,
                action_context_id=action_context_id,
                context=context,
                spool=spool,
                call_stack=next_stack,
                event_context_id=event_context_id,
            )

        return ActionExecutionResult(status='failed', reason='unsupported action type')

    def _warmup_action(self, *, action: ActionSpec, schema: HttpSchemaSpec, visited: set[str]) -> None:
        action_key = action.id or f'inline:{id(action)}'
        if action_key in visited:
            return
        visited.add(action_key)

        if isinstance(action, ProxyActionSpec):
            if action.response_match is not None and action.response_match.body is not None:
                cache_key = id(action.response_match.body)
                if cache_key not in self._response_body_candidate_cache:
                    self._response_body_candidate_cache[cache_key] = compile_response_body_candidate(
                        route_id='response_match',
                        matcher=action.response_match.body,
                    )

            for handler in (action.on_timeout, action.on_tls_error, action.on_disconnect, action.on_network_error):
                if handler is not None:
                    self._warmup_handler(handler=handler, schema=schema, visited=visited)

    def _warmup_handler(self, *, handler: ActionHandlerSpec, schema: HttpSchemaSpec, visited: set[str]) -> None:
        if isinstance(handler, str):
            if handler in (SYSTEM_COMMAND_SKIP, SYSTEM_COMMAND_DROP_REQUEST):
                return
            action = schema.actions_catalog.get(handler)
            if action is not None:
                self._warmup_action(action=action, schema=schema, visited=visited)
            return
        self._warmup_action(action=handler, schema=schema, visited=visited)

    async def _build_mock_payload(
        self,
        *,
        action: MockActionSpec,
        context: RouteExecutionContext,
        template_context_extra: dict[str, Any] | None = None,
    ) -> MockResponsePayload | None:
        bindings = dict(context.bindings)
        dataset_ctx: Any = None

        if action.dataset is not None:
            lookup_result = await lookup_dataset_binding(
                dataset_storage=self._deps.dataset_storage,
                binding=action.dataset,
                request=context.request,
                route=context.route,
                bindings=bindings,
            )
            if lookup_result is ActionSkipSignal:
                return None
            if lookup_result is ActionFailSignal:
                raise ActionFailSignal('dataset lookup failed with fail_step')
            dataset_ctx = lookup_result

        template_context: dict[str, Any] = dict(bindings)
        if template_context_extra:
            template_context.update(template_context_extra)
        template_context['dataset'] = dataset_ctx

        return resolve_mock_response(action.response, template_context)

    async def _execute_proxy_action(
        self,
        *,
        action: ProxyActionSpec,
        action_context_id: str,
        context: RouteExecutionContext,
        spool: SpoolResult,
        call_stack: set[str],
        event_context_id: str | None,
    ) -> ActionExecutionResult:
        state_ticket = None

        try:
            state_ticket = await acquire_state_lock(
                action=action,
                action_context_id=action_context_id,
                route=context.route,
                request=context.request,
                service=self._deps.state_machine_service,
                subject_resolver=self._deps.state_lock_subject_resolver,
                inline_machine_ids=self._inline_machine_ids,
            )
            if action.state is not None and state_ticket is None:
                return ActionExecutionResult(status='skip', reason='state selector rejected action')

            request_headers = proxy_request_headers(context.request)
            query_params = proxy_query_params(context.request.query_params)
            target = {
                'scheme': context.request.socket_address.scheme.value.lower()
                if context.request.socket_address is not None
                else 'http',
                'host': context.request.socket_address.host
                if context.request.socket_address is not None
                else 'localhost',
                'port': context.request.socket_address.port if context.request.socket_address is not None else None,
                'path': context.request.path,
            }
            request_body_override: bytes | None = None

            if action.request_modify is not None:
                request_mutator = resolve_request_mutator(entry=action.request_modify, mutators=context.schema.mutators)
                request_body_ops = apply_request_mutator(
                    mutator=request_mutator,
                    request_headers=request_headers,
                    query_params=query_params,
                    target=target,
                    bindings=context.bindings,
                )
                if request_body_ops:
                    request_body_override = await GLOBAL_RUST_DATAPIPELINE_FACADE.mutate_json_body(
                        spool=spool,
                        body_ops=request_body_ops,
                        content_type=self._header_value_pairs(request_headers, 'content-type'),
                        output_content_encoding=self._header_value_pairs(request_headers, 'content-encoding'),
                        spool_memory_limit_bytes=self._deps.spool_memory_limit_bytes,
                        temp_dir=self._deps.temp_dir,
                        rust_push_timeout_ms=30_000,
                        max_body_bytes=None,
                    )

            upstream_url = build_target_url(target)
            await self._log_event(
                event_context_id,
                level=EventLogLevel.INFO,
                event='upstream.request_sent',
                data={
                    'upstream_url': upstream_url,
                    'method': context.request.method.value,
                    'query_params': query_params,
                },
            )

            upstream_request = self._deps.proxy_http_client.build_request(
                method=context.request.method.value,
                url=upstream_url,
                headers=request_headers,
                params=query_params,
                content=request_body_override if request_body_override is not None else iter_spool_chunks(spool),
            )
            upstream = await self._deps.proxy_http_client.send(upstream_request, stream=True)

            status_code = upstream.status_code
            headers = proxy_response_headers(upstream.headers)
            await self._log_event(
                event_context_id,
                level=EventLogLevel.INFO,
                event='upstream.response_received',
                data={'url': str(upstream.url), 'status_code': status_code},
            )

            matched_spool: SpoolResult | None = None
            if action.response_match is not None:
                matched, reason, matched_spool = await self._evaluate_response_match(action=action, upstream=upstream)
                if not matched:
                    await transition_state(
                        action=action,
                        ticket=state_ticket,
                        event='response_mismatch',
                        service=self._deps.state_machine_service,
                    )
                    if matched_spool is not None:
                        await cleanup_spool(matched_spool)
                    await self._log_event(
                        event_context_id,
                        level=EventLogLevel.WARNING,
                        event='proxy.response_mismatch',
                        message=reason,
                    )
                    return ActionExecutionResult(status='skip', reason=reason or 'response mismatch')

            response_body_ops: dict[str, Any] | None = None
            if action.response_modify is not None:
                response_mutator = resolve_response_mutator(
                    entry=action.response_modify, mutators=context.schema.mutators
                )
                status_code, response_body_ops = apply_response_mutator(
                    mutator=response_mutator,
                    headers=headers,
                    status_code=status_code,
                    bindings=context.bindings,
                )
            if action.patch_cors:
                apply_cors_patch(headers)

            await transition_state(
                action=action, ticket=state_ticket, event='success', service=self._deps.state_machine_service
            )
            await self._log_event(
                event_context_id,
                level=EventLogLevel.INFO,
                event='response.send_prepared',
                data={'status_code': status_code, 'streaming': True},
            )

            stream: AsyncIterable[bytes]
            if response_body_ops is not None:
                response_spool = matched_spool
                if response_spool is None:
                    response_spool = await self._capture_upstream_spool(upstream)
                try:
                    mutated_response_body = await GLOBAL_RUST_DATAPIPELINE_FACADE.mutate_json_body(
                        spool=response_spool,
                        body_ops=response_body_ops,
                        content_type=headers.get('content-type'),
                        output_content_encoding=headers.get('content-encoding'),
                        spool_memory_limit_bytes=self._deps.spool_memory_limit_bytes,
                        temp_dir=self._deps.temp_dir,
                        rust_push_timeout_ms=30_000,
                        max_body_bytes=None,
                    )
                finally:
                    await cleanup_spool(response_spool)
                remove_header_dict(headers, 'content-length')
                if 'content-encoding' in headers and headers['content-encoding'].strip() == '':
                    remove_header_dict(headers, 'content-encoding')
                headers['content-length'] = str(len(mutated_response_body))
                response = Response(status_code=status_code, headers=headers, content=mutated_response_body)
                return ActionExecutionResult(
                    status='success',
                    response=response,
                    action_name=action.do,
                    upstream_url=upstream_url,
                )
            elif matched_spool is not None:
                remove_header_dict(headers, 'content-encoding')
                remove_header_dict(headers, 'content-length')
                stream = iter_spool_chunks_with_cleanup(matched_spool)
            else:
                stream = iter_upstream_chunks(upstream)

            response = StreamingResponse(
                content=self._iter_response_stream_with_events(event_context_id=event_context_id, source=stream),
                status_code=status_code,
                headers=headers,
            )
            return ActionExecutionResult(
                status='success',
                response=response,
                action_name=action.do,
                upstream_url=upstream_url,
            )

        except httpx.HTTPError as exc:
            event_kind = classify_proxy_http_error(exc)
            await transition_state(
                action=action, ticket=state_ticket, event=event_kind, service=self._deps.state_machine_service
            )
            await self._log_event(
                event_context_id,
                level=EventLogLevel.WARNING,
                event='proxy.http_error',
                message=str(exc),
                data={'kind': event_kind},
            )
            handler = self._resolve_proxy_error_handler(action=action, event=event_kind)
            if handler is None:
                return ActionExecutionResult(status='skip', reason=f'proxy error without handler: {exc}')
            return await self._execute_action_handler(
                handler=handler,
                action_context_id=action_context_id,
                context=context,
                spool=spool,
                call_stack=call_stack,
                parent_event_context_id=event_context_id,
            )
        except Exception as exc:
            await transition_state(
                action=action, ticket=state_ticket, event='failure', service=self._deps.state_machine_service
            )
            await self._log_event(
                event_context_id,
                level=EventLogLevel.ERROR,
                event='proxy.failed',
                message=str(exc),
            )
            return ActionExecutionResult(status='failed', reason=str(exc))
        finally:
            if state_ticket is not None:
                await release_state_lock(ticket=state_ticket, service=self._deps.state_machine_service)

    async def _execute_action_handler(
        self,
        *,
        handler: ActionHandlerSpec,
        action_context_id: str,
        context: RouteExecutionContext,
        spool: SpoolResult,
        call_stack: set[str],
        parent_event_context_id: str | None,
        extra_template_context: dict[str, Any] | None = None,
    ) -> ActionExecutionResult:
        if isinstance(handler, str):
            if handler == SYSTEM_COMMAND_SKIP:
                return ActionExecutionResult(status='skip', reason='event handler requested skip')
            if handler == SYSTEM_COMMAND_DROP_REQUEST:
                return ActionExecutionResult(
                    status='success',
                    action_name='DROP_REQUEST',
                    response=Response(status_code=444, headers={'connection': 'close'}, content=b''),
                )

            action = resolve_event_action(action_id=handler, context=context)
            if action is None:
                return ActionExecutionResult(status='failed', reason=f'on_event action not found: {handler}')

            event_context_id = await self._create_child_context(
                parent_event_context_id,
                kind='action_handler',
                name=f'on_event:{handler}',
                metadata={'handler': 'on_event', 'action_id': handler},
            )
            return await self._execute_action(
                action=action,
                action_context_id=f'{action_context_id}:event:{handler}',
                context=context,
                spool=spool,
                call_stack=call_stack,
                event_context_id=event_context_id,
                template_context_extra=extra_template_context,
            )

        event_context_id = await self._create_child_context(
            parent_event_context_id,
            kind='action_handler',
            name='inline_handler',
            metadata={'handler': 'inline_action'},
        )
        return await self._execute_action(
            action=handler,
            action_context_id=f'{action_context_id}:inline-handler',
            context=context,
            spool=spool,
            call_stack=call_stack,
            event_context_id=event_context_id,
            template_context_extra=extra_template_context,
        )

    async def _evaluate_response_match(
        self,
        *,
        action: ProxyActionSpec,
        upstream: httpx.Response,
    ) -> tuple[bool, str | None, SpoolResult | None]:
        matcher = action.response_match
        if matcher is None:
            return True, None, None

        if matcher.status_code is not None and not match_status_code(upstream.status_code, matcher.status_code):
            await upstream.aclose()
            return False, f'status_code={upstream.status_code} mismatch', None

        for header_matcher in matcher.headers:
            if not match_response_header(upstream.headers, header_matcher):
                await upstream.aclose()
                return False, f'header mismatch for key={header_matcher.key}', None

        if matcher.body is None:
            return True, None, None

        cache_key = id(matcher.body)
        candidate = self._response_body_candidate_cache.get(cache_key)
        if candidate is None:
            candidate = compile_response_body_candidate(route_id='response_match', matcher=matcher.body)
            self._response_body_candidate_cache[cache_key] = candidate
        if isinstance(candidate, str):
            await upstream.aclose()
            return False, candidate, None

        pipeline = InboundDataPipeline(
            source=iter_upstream_chunks(upstream),
            candidates=[candidate],
            control_client=FinalizeInboundControl(),
            content_encoding=upstream.headers.get('content-encoding'),
            content_type=upstream.headers.get('content-type'),
            config=InboundDataPipelineConfig(
                spool_memory_limit_bytes=self._deps.spool_memory_limit_bytes,
                temp_dir=self._deps.temp_dir,
            ),
        )
        result = await pipeline.run()

        if result.outcome == PipelineOutcome.FAILED:
            await cleanup_spool(result.spool)
            return False, f'response body matcher failed: {result.failure_reason or "unknown"}', None
        if 'response_match' not in result.matched_rule_ids:
            await cleanup_spool(result.spool)
            return False, result.parse_error or 'response body predicates mismatch', None
        return True, None, result.spool

    async def _capture_upstream_spool(self, upstream: httpx.Response) -> SpoolResult:
        pipeline = InboundDataPipeline(
            source=iter_upstream_chunks(upstream),
            candidates=[
                InboundCandidate(
                    rule_id='response_capture',
                    rank_key=0,
                    compile_order=0,
                )
            ],
            control_client=FinalizeInboundControl(),
            content_encoding=upstream.headers.get('content-encoding'),
            content_type=upstream.headers.get('content-type'),
            config=InboundDataPipelineConfig(
                spool_memory_limit_bytes=self._deps.spool_memory_limit_bytes,
                temp_dir=self._deps.temp_dir,
            ),
        )
        result = await pipeline.run()
        if result.outcome == PipelineOutcome.FAILED:
            await cleanup_spool(result.spool)
            raise RuntimeError(f"failed to capture upstream body for mutation: {result.failure_reason or 'unknown'}")
        return result.spool

    async def _iter_response_stream_with_events(
        self,
        *,
        event_context_id: str | None,
        source: AsyncIterable[bytes],
    ) -> AsyncIterable[bytes]:
        await self._log_event(
            event_context_id,
            level=EventLogLevel.INFO,
            event='response.send_started',
        )
        try:
            async for chunk in source:
                yield chunk
        finally:
            await self._log_event(
                event_context_id,
                level=EventLogLevel.INFO,
                event='response.send_finished',
            )

    @staticmethod
    def _header_value_pairs(headers: list[tuple[str, str]], key: str) -> str | None:
        lower = key.lower()
        for header_key, header_value in headers:
            if header_key.lower() == lower:
                return header_value
        return None

    @staticmethod
    def _resolve_proxy_error_handler(*, action: ProxyActionSpec, event: str) -> ActionHandlerSpec | None:
        if event == 'timeout':
            return action.on_timeout
        if event == 'tls_error':
            return action.on_tls_error
        if event == 'disconnect':
            return action.on_disconnect
        if event == 'network_error':
            return action.on_network_error
        return None

    @staticmethod
    def _handler_name(handler: Any) -> str:
        if isinstance(handler, str):
            return handler
        return handler.id or handler.do

    async def _create_child_context(
        self,
        parent_context_id: str | None,
        *,
        kind: str,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str | None:
        if self._deps.event_log is None or parent_context_id is None:
            return None
        try:
            return await self._deps.event_log.create_child_context(
                parent_context_id=parent_context_id,
                kind=kind,
                name=name,
                metadata=jsonable_dict(metadata),
            )
        except Exception:
            return None

    async def _log_event(
        self,
        context_id: str | None,
        *,
        level: EventLogLevel,
        event: str,
        message: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        if self._deps.event_log is None or context_id is None:
            return
        try:
            await self._deps.event_log.append(
                context_id=context_id,
                level=level,
                event=event,
                message=message,
                data=jsonable_dict(data),
            )
        except Exception:
            return
