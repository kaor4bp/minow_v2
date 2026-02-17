from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import httpx
from starlette.background import BackgroundTasks

from minow.core.datasets import DatasetStorage
from minow.core.event_log.protocol import EventLog
from minow.core.http.orchestrator_v2.models import ListenCaptureEvent
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.document import HttpRouteSpec
from minow.core.state_machine import StateMachineService

StateLockSubjectResolver = Callable[[HttpRouteSpec, HttpRequest], str]
ListenEventSink = Callable[[ListenCaptureEvent], Awaitable[None]]


class EmitListenCaptureCallback(Protocol):
    async def __call__(
        self, *, background_tasks: BackgroundTasks | None, event: ListenCaptureEvent
    ) -> None: ...  # pragma: no cover


@dataclass(slots=True)
class HttpActionExecutorDeps:
    proxy_http_client: httpx.AsyncClient
    temp_dir: str | None
    spool_memory_limit_bytes: int
    dataset_storage: DatasetStorage | None
    state_machine_service: StateMachineService | None
    state_lock_subject_resolver: StateLockSubjectResolver
    event_log: EventLog | None
    emit_listen_capture: EmitListenCaptureCallback
