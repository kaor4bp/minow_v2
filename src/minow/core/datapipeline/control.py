from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ControlDirective(str, Enum):
    CONTINUE_SCAN = 'continue_scan'
    FINALIZE_MATCH_SET = 'finalize_match_set'
    START_TRANSFER = 'start_transfer'
    ABORT = 'abort'


class PipelineCheckpoint(str, Enum):
    INBOUND_MATCH_SNAPSHOT = 'inbound_match_snapshot'
    BEFORE_TRANSFER = 'before_transfer'


@dataclass(slots=True)
class ControlDecision:
    checkpoint: PipelineCheckpoint
    directive: ControlDirective
    rule_id: str | None = None
    reason: str | None = None


def validate_control_decision(decision: ControlDecision) -> None:
    if decision.checkpoint == PipelineCheckpoint.INBOUND_MATCH_SNAPSHOT:
        if decision.directive not in (
            ControlDirective.CONTINUE_SCAN,
            ControlDirective.FINALIZE_MATCH_SET,
            ControlDirective.ABORT,
        ):
            raise ValueError('INBOUND_MATCH_SNAPSHOT accepts only CONTINUE_SCAN|FINALIZE_MATCH_SET|ABORT')
        return

    if decision.checkpoint == PipelineCheckpoint.BEFORE_TRANSFER:
        if decision.directive not in (ControlDirective.START_TRANSFER, ControlDirective.ABORT):
            raise ValueError('BEFORE_TRANSFER accepts only START_TRANSFER|ABORT')
        if decision.directive == ControlDirective.START_TRANSFER and decision.rule_id is None:
            raise ValueError('START_TRANSFER requires rule_id')
