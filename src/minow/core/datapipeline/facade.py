from __future__ import annotations

import asyncio
from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass

from minow.core.datapipeline.predicates import RulePredicateSpec
from minow.core.datapipeline.proto import PredicateSpec, PredicateSupportReport
from minow.core.datapipeline.rust_backend import (
    RustInboundRunResult,
    mutate_json_body_via_rust,
    run_rust_inbound,
    test_predicate_support_via_rust,
)
from minow.core.datapipeline.types import SpoolResult


@dataclass(slots=True, frozen=True)
class RustInboundFacadeConfig:
    content_encoding: str | None
    content_type: str | None
    spool_memory_limit_bytes: int
    temp_dir: str | None
    rust_push_timeout_ms: int
    max_body_bytes: int | None
    collect_job_timings: bool
    max_flat_and_clauses: int


@dataclass(slots=True, frozen=True)
class WinCandidate:
    rule_id: str


class RustInboundRunHandle:
    def __init__(self, task: asyncio.Task[RustInboundRunResult | None]) -> None:
        self._task = task
        self._spool_future: asyncio.Future[SpoolResult] = asyncio.get_running_loop().create_future()
        self._winner_queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._result_future: asyncio.Future[RustInboundRunResult | None] = asyncio.get_running_loop().create_future()
        self._task.add_done_callback(self._on_done)

    def _on_done(self, task: asyncio.Task[RustInboundRunResult | None]) -> None:
        try:
            result = task.result()
        except Exception as exc:  # pragma: no cover - defensive
            if not self._spool_future.done():
                self._spool_future.set_exception(exc)
            if not self._result_future.done():
                self._result_future.set_exception(exc)
            self._winner_queue.put_nowait(None)
            return

        if not self._result_future.done():
            self._result_future.set_result(result)

        if result is not None and not self._spool_future.done():
            self._spool_future.set_result(result.spool)
        elif not self._spool_future.done():
            self._spool_future.set_result(SpoolResult(total_bytes=0))

        if result is not None:
            for rule_id in result.match_result.matched_rule_ids:
                self._winner_queue.put_nowait(rule_id)
        self._winner_queue.put_nowait(None)

    async def iter_win_candidates(self) -> AsyncIterator[WinCandidate]:
        while True:
            item = await self._winner_queue.get()
            if item is None:
                break
            yield WinCandidate(rule_id=item)

    async def wait_until_spool(self) -> SpoolResult:
        return await self._spool_future

    async def wait_until_finished(self) -> RustInboundRunResult | None:
        return await self._result_future

    async def close(self) -> None:
        if self._task.done():
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            return


class RustDataPipelineFacade:
    def run_inbound(
        self,
        *,
        source: AsyncIterable[bytes],
        rule_specs: list[RulePredicateSpec],
        requires_json_matching: bool,
        config: RustInboundFacadeConfig,
    ) -> RustInboundRunHandle:
        task = asyncio.create_task(
            run_rust_inbound(
                source=source,
                rule_specs=rule_specs,
                requires_json_matching=requires_json_matching,
                content_encoding=config.content_encoding,
                content_type=config.content_type,
                spool_memory_limit_bytes=config.spool_memory_limit_bytes,
                temp_dir=config.temp_dir,
                rust_push_timeout_ms=config.rust_push_timeout_ms,
                max_body_bytes=config.max_body_bytes,
                collect_job_timings=config.collect_job_timings,
                max_flat_and_clauses=config.max_flat_and_clauses,
            )
        )
        return RustInboundRunHandle(task)

    async def mutate_data(
        self,
        *,
        spool: SpoolResult,
        body_ops: dict[str, object],
        content_type: str | None,
        output_content_encoding: str | None = None,
        output_charset: str | None = None,
        spool_memory_limit_bytes: int,
        temp_dir: str | None,
        rust_push_timeout_ms: int,
        max_body_bytes: int | None,
    ) -> bytes:
        return await mutate_json_body_via_rust(
            spool=spool,
            body_ops=body_ops,
            content_type=content_type,
            output_content_encoding=output_content_encoding,
            output_charset=output_charset,
            spool_memory_limit_bytes=spool_memory_limit_bytes,
            temp_dir=temp_dir,
            rust_push_timeout_ms=rust_push_timeout_ms,
            max_body_bytes=max_body_bytes,
        )

    async def mutate_json_body(
        self,
        *,
        spool: SpoolResult,
        body_ops: dict[str, object],
        content_type: str | None,
        output_content_encoding: str | None = None,
        output_charset: str | None = None,
        spool_memory_limit_bytes: int,
        temp_dir: str | None,
        rust_push_timeout_ms: int,
        max_body_bytes: int | None,
    ) -> bytes:
        return await self.mutate_data(
            spool=spool,
            body_ops=body_ops,
            content_type=content_type,
            output_content_encoding=output_content_encoding,
            output_charset=output_charset,
            spool_memory_limit_bytes=spool_memory_limit_bytes,
            temp_dir=temp_dir,
            rust_push_timeout_ms=rust_push_timeout_ms,
            max_body_bytes=max_body_bytes,
        )

    def test_predicate(self, *, spec: PredicateSpec) -> PredicateSupportReport:
        return test_predicate_support_via_rust(spec)


GLOBAL_RUST_DATAPIPELINE_FACADE = RustDataPipelineFacade()
