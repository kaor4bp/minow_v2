from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Response
from starlette.background import BackgroundTasks

from minow.core.datapipeline import ControlDecision, ControlDirective, InboundDataPipelineResult, PipelineCheckpoint
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.actions import ActionSpec
from minow.core.http.schemas.routes.document import HttpListenTapSpec, HttpRouteSpec, HttpSchemaSpec


@dataclass(slots=True, frozen=True)
class RuleCompileIssue:
    route_id: str
    reason: str


@dataclass(slots=True, frozen=True)
class MockResponsePayload:
    status_code: int
    headers: dict[str, str]
    body: bytes


@dataclass(slots=True, frozen=True)
class ListenCaptureEvent:
    rule_id: str
    method: str
    path: str
    body_size: int
    spool_file_path: str | None
    body_preview_utf8: str | None


@dataclass(slots=True)
class HttpInboundOrchestrationResult:
    routing_snapshot_version: int
    routed_route_ids: list[str]
    matched_listen_tap_ids: list[str]
    unsupported_route_ids: list[str]
    compile_issues: list[RuleCompileIssue]
    selected_route_id: str | None
    pipeline: InboundDataPipelineResult
    selected_route: HttpRouteSpec | None = None


@dataclass(slots=True)
class HttpRequestExecutionResult:
    inbound: HttpInboundOrchestrationResult
    response: Response
    retained_spool_file_path: str | None
    executed_rule_id: str | None = None
    executed_action: str | None = None
    executed_upstream_url: str | None = None
    request_context_id: str | None = None


@dataclass(slots=True, frozen=True)
class HttpActionExecutionInput:
    request: HttpRequest
    inbound: HttpInboundOrchestrationResult
    schema: HttpSchemaSpec
    routes_by_id: dict[str, HttpRouteSpec]
    listen_taps_by_id: dict[str, HttpListenTapSpec]
    background_tasks: BackgroundTasks | None
    request_context_id: str | None


@dataclass(slots=True, frozen=True)
class ActionExecutionResult:
    status: str
    response: Response | None = None
    action_name: str | None = None
    upstream_url: str | None = None
    reason: str | None = None


@dataclass(slots=True, frozen=True)
class StateLockTicket:
    machine_id: str
    subject_id: str
    lock_owner: str
    selector: object


@dataclass(slots=True, frozen=True)
class RouteExecutionContext:
    request: HttpRequest
    route: HttpRouteSpec
    schema: HttpSchemaSpec
    bindings: dict[str, Any]
    catalog: dict[str, ActionSpec]


class FinalizeInboundControl:
    async def decide(self, checkpoint: PipelineCheckpoint, snapshot: object) -> ControlDecision:
        _ = snapshot
        return ControlDecision(
            checkpoint=checkpoint,
            directive=ControlDirective.FINALIZE_MATCH_SET,
        )


class ActionSkipSignal(Exception):
    pass


class ActionFailSignal(Exception):
    pass
