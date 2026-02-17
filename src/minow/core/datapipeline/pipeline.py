from __future__ import annotations

import os
from collections.abc import AsyncIterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from minow.core.datapipeline.control import (
    ControlDecision,
    ControlDirective,
    PipelineCheckpoint,
    validate_control_decision,
)
from minow.core.datapipeline.facade import (
    GLOBAL_RUST_DATAPIPELINE_FACADE,
    RustDataPipelineFacade,
    RustInboundFacadeConfig,
)
from minow.core.datapipeline.predicates import JsonPredicate, PredicatesGroup, RulePredicateSpec
from minow.core.datapipeline.types import JsonMatchResult, SpoolResult


class PipelineOutcome(StrEnum):
    SUCCESS = 'SUCCESS'
    NO_MATCH = 'NO_MATCH'
    FAILED = 'FAILED'


@dataclass(slots=True, frozen=True)
class InboundCandidate:
    rule_id: str
    rank_key: int = 0
    compile_order: int = 0
    json_predicates: RulePredicateSpec = field(
        default_factory=lambda: RulePredicateSpec(rule_id='', allow_materialization=True)
    )


@dataclass(slots=True)
class MatchSnapshot:
    matched_rule_ids: list[str]
    rejected_rule_ids: list[str]
    hard_failed_rule_ids: list[str]
    parse_error: str | None
    total_bytes: int


@dataclass(slots=True)
class InboundDataPipelineResult:
    outcome: PipelineOutcome
    matched_rule_ids: list[str]
    rejected_rule_ids: list[str]
    hard_failed_rule_ids: list[str]
    spool: SpoolResult
    job_timings_ms: dict[str, float] | None = None
    parse_error: str | None = None
    failure_reason: str | None = None


@dataclass(slots=True)
class InboundDataPipelineConfig:
    spool_memory_limit_bytes: int = 2 * 1024 * 1024
    max_control_rounds: int = 4
    temp_dir: str | None = None
    collect_job_timings: bool = False
    rust_push_timeout_ms: int = 30_000
    max_body_bytes: int | None = None
    rust_max_flat_and_clauses: int = 2048


class ControlClient(Protocol):
    async def decide(self, checkpoint: PipelineCheckpoint, snapshot: MatchSnapshot) -> ControlDecision: ...


class FinalizeMatchSetControl:
    async def decide(self, checkpoint: PipelineCheckpoint, snapshot: MatchSnapshot) -> ControlDecision:
        _ = snapshot
        return ControlDecision(
            checkpoint=checkpoint,
            directive=ControlDirective.FINALIZE_MATCH_SET,
        )


class InboundDataPipeline:
    def __init__(
        self,
        *,
        source: AsyncIterable[bytes],
        candidates: list[InboundCandidate],
        control_client: ControlClient,
        content_encoding: str | None,
        content_type: str | None,
        config: InboundDataPipelineConfig | None = None,
        facade: RustDataPipelineFacade | None = None,
    ) -> None:
        self._source = source
        self._control = control_client
        self._content_encoding = content_encoding
        self._content_type = content_type
        self._config = config or InboundDataPipelineConfig()
        self._facade = facade or GLOBAL_RUST_DATAPIPELINE_FACADE
        self._candidates = sorted(candidates, key=lambda item: (-item.rank_key, item.compile_order))

    async def run(self) -> InboundDataPipelineResult:
        if not self._candidates:
            return InboundDataPipelineResult(
                outcome=PipelineOutcome.NO_MATCH,
                matched_rule_ids=[],
                rejected_rule_ids=[],
                hard_failed_rule_ids=[],
                spool=SpoolResult(total_bytes=0),
            )

        requires_json_matching = _requires_json_matching(self._candidates)
        rule_specs = [candidate.json_predicates for candidate in self._candidates]

        rust_push_timeout_ms = max(
            1,
            int(
                _env_int(
                    'MINOW_DATAPIPELINE_RUST_PUSH_TIMEOUT_MS',
                    default=self._config.rust_push_timeout_ms,
                    min_value=1,
                )
            ),
        )

        max_body_bytes = self._config.max_body_bytes
        if max_body_bytes is None:
            env_max_body = os.getenv('MINOW_DATAPIPELINE_RUST_MAX_BODY_BYTES')
            if env_max_body is not None and env_max_body != '':
                max_body_bytes = int(env_max_body)

        handle = self._facade.run_inbound(
            source=self._source,
            rule_specs=rule_specs,
            requires_json_matching=requires_json_matching,
            config=RustInboundFacadeConfig(
                content_encoding=self._content_encoding,
                content_type=self._content_type,
                spool_memory_limit_bytes=self._config.spool_memory_limit_bytes,
                temp_dir=self._config.temp_dir,
                rust_push_timeout_ms=rust_push_timeout_ms,
                max_body_bytes=max_body_bytes,
                collect_job_timings=self._config.collect_job_timings,
                max_flat_and_clauses=self._config.rust_max_flat_and_clauses,
            ),
        )
        rust_result = await handle.wait_until_finished()
        spool = await handle.wait_until_spool()
        matched_rule_ids: list[str] = []
        async for winner in handle.iter_win_candidates():
            matched_rule_ids.append(winner.rule_id)

        if rust_result is None:
            return InboundDataPipelineResult(
                outcome=PipelineOutcome.FAILED,
                matched_rule_ids=[],
                rejected_rule_ids=[],
                hard_failed_rule_ids=[candidate.rule_id for candidate in self._candidates],
                spool=SpoolResult(total_bytes=0),
                failure_reason='rust backend is unavailable',
            )

        if matched_rule_ids:
            rust_result.match_result.matched_rule_ids = matched_rule_ids

        if rust_result.failure_reason is not None:
            return InboundDataPipelineResult(
                outcome=PipelineOutcome.FAILED,
                matched_rule_ids=rust_result.match_result.matched_rule_ids,
                rejected_rule_ids=rust_result.match_result.rejected_rule_ids,
                hard_failed_rule_ids=rust_result.match_result.hard_failed_rule_ids,
                spool=spool,
                job_timings_ms=rust_result.job_timings_ms,
                parse_error=rust_result.match_result.parse_error,
                failure_reason=rust_result.failure_reason,
            )

        return await self._resolve_control(
            rust_result.match_result,
            spool,
            rust_result.job_timings_ms,
        )

    async def _resolve_control(
        self,
        match_result: JsonMatchResult,
        spool: SpoolResult,
        timings_ms: dict[str, float] | None,
    ) -> InboundDataPipelineResult:
        snapshot = MatchSnapshot(
            matched_rule_ids=match_result.matched_rule_ids,
            rejected_rule_ids=match_result.rejected_rule_ids,
            hard_failed_rule_ids=match_result.hard_failed_rule_ids,
            parse_error=match_result.parse_error,
            total_bytes=spool.total_bytes,
        )

        decision: ControlDecision | None = None
        for _ in range(self._config.max_control_rounds):
            decision = await self._control.decide(PipelineCheckpoint.INBOUND_MATCH_SNAPSHOT, snapshot)
            validate_control_decision(decision)
            if decision.directive != ControlDirective.CONTINUE_SCAN:
                break

        if decision is None or decision.directive == ControlDirective.CONTINUE_SCAN:
            return InboundDataPipelineResult(
                outcome=PipelineOutcome.FAILED,
                matched_rule_ids=snapshot.matched_rule_ids,
                rejected_rule_ids=snapshot.rejected_rule_ids,
                hard_failed_rule_ids=snapshot.hard_failed_rule_ids,
                spool=spool,
                job_timings_ms=timings_ms,
                parse_error=snapshot.parse_error,
                failure_reason='control loop did not finalize match set',
            )

        if decision.directive == ControlDirective.ABORT:
            return InboundDataPipelineResult(
                outcome=PipelineOutcome.FAILED,
                matched_rule_ids=snapshot.matched_rule_ids,
                rejected_rule_ids=snapshot.rejected_rule_ids,
                hard_failed_rule_ids=snapshot.hard_failed_rule_ids,
                spool=spool,
                job_timings_ms=timings_ms,
                parse_error=snapshot.parse_error,
                failure_reason=decision.reason or 'aborted by orchestrator',
            )

        if decision.directive != ControlDirective.FINALIZE_MATCH_SET:
            return InboundDataPipelineResult(
                outcome=PipelineOutcome.FAILED,
                matched_rule_ids=snapshot.matched_rule_ids,
                rejected_rule_ids=snapshot.rejected_rule_ids,
                hard_failed_rule_ids=snapshot.hard_failed_rule_ids,
                spool=spool,
                job_timings_ms=timings_ms,
                parse_error=snapshot.parse_error,
                failure_reason=f'unexpected directive for inbound checkpoint: {decision.directive}',
            )

        outcome = PipelineOutcome.SUCCESS if snapshot.matched_rule_ids else PipelineOutcome.NO_MATCH
        return InboundDataPipelineResult(
            outcome=outcome,
            matched_rule_ids=snapshot.matched_rule_ids,
            rejected_rule_ids=snapshot.rejected_rule_ids,
            hard_failed_rule_ids=snapshot.hard_failed_rule_ids,
            spool=spool,
            job_timings_ms=timings_ms,
            parse_error=snapshot.parse_error,
        )


def _requires_json_matching(candidates: list[InboundCandidate]) -> bool:
    for candidate in candidates:
        if _group_has_predicates(candidate.json_predicates.group):
            return True
    return False


def _group_has_predicates(group: PredicatesGroup) -> bool:
    for item in group.items:
        if isinstance(item, JsonPredicate):
            return True
        if isinstance(item, PredicatesGroup) and _group_has_predicates(item):
            return True
    return False


def _env_int(name: str, *, default: int, min_value: int | None = None) -> int:
    raw = os.getenv(name)
    if raw is None or raw == '':
        result = default
    else:
        try:
            result = int(raw)
        except ValueError:
            result = default
    if min_value is not None and result < min_value:
        return min_value
    return result
