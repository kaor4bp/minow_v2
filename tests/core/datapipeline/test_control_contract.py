from __future__ import annotations

import pytest

from minow.core.datapipeline import ControlDecision, ControlDirective, PipelineCheckpoint, validate_control_decision


def test_inbound_snapshot_accepts_continue() -> None:
    decision = ControlDecision(
        checkpoint=PipelineCheckpoint.INBOUND_MATCH_SNAPSHOT,
        directive=ControlDirective.CONTINUE_SCAN,
    )
    validate_control_decision(decision)


def test_inbound_snapshot_rejects_start_transfer() -> None:
    decision = ControlDecision(
        checkpoint=PipelineCheckpoint.INBOUND_MATCH_SNAPSHOT,
        directive=ControlDirective.START_TRANSFER,
    )
    with pytest.raises(ValueError, match='INBOUND_MATCH_SNAPSHOT accepts only'):
        validate_control_decision(decision)


def test_before_transfer_requires_rule_id_for_start_transfer() -> None:
    decision = ControlDecision(
        checkpoint=PipelineCheckpoint.BEFORE_TRANSFER,
        directive=ControlDirective.START_TRANSFER,
    )
    with pytest.raises(ValueError, match='START_TRANSFER requires rule_id'):
        validate_control_decision(decision)


def test_before_transfer_accepts_start_transfer_with_rule_id() -> None:
    decision = ControlDecision(
        checkpoint=PipelineCheckpoint.BEFORE_TRANSFER,
        directive=ControlDirective.START_TRANSFER,
        rule_id='rule-42',
    )
    validate_control_decision(decision)


def test_before_transfer_rejects_continue_scan() -> None:
    decision = ControlDecision(
        checkpoint=PipelineCheckpoint.BEFORE_TRANSFER,
        directive=ControlDirective.CONTINUE_SCAN,
    )
    with pytest.raises(ValueError, match='BEFORE_TRANSFER accepts only'):
        validate_control_decision(decision)
