from __future__ import annotations

import gzip
import json
import zlib

import brotli
import pytest

from minow.core.datapipeline import (
    ControlDecision,
    ControlDirective,
    InboundCandidate,
    InboundDataPipeline,
    InboundDataPipelineConfig,
    JsonPredicate,
    MatchSnapshot,
    PipelineCheckpoint,
    PipelineOutcome,
    PredicatesGroup,
    RulePredicateSpec,
)
from minow.core.datapipeline.rust_dataplane import get_rust_datapipeline_lib


async def _chunked(data: bytes, size: int = 7):
    for offset in range(0, len(data), size):
        yield data[offset : offset + size]


class _FinalizeControl:
    async def decide(self, checkpoint: PipelineCheckpoint, snapshot: MatchSnapshot) -> ControlDecision:
        _ = snapshot
        return ControlDecision(checkpoint=checkpoint, directive=ControlDirective.FINALIZE_MATCH_SET)


class _ContinueControl:
    async def decide(self, checkpoint: PipelineCheckpoint, snapshot: MatchSnapshot) -> ControlDecision:
        _ = snapshot
        return ControlDecision(checkpoint=checkpoint, directive=ControlDirective.CONTINUE_SCAN)


def _require_rust_available(monkeypatch: pytest.MonkeyPatch) -> None:
    if get_rust_datapipeline_lib() is None:
        pytest.skip('rust datapipeline library is unavailable in test environment')


def _candidate_eq(*, rule_id: str, path: str, value: object, rank: int = 100, order: int = 0) -> InboundCandidate:
    pointer_path = path if path.startswith('/') else '/' + '/'.join(part for part in path.split('.') if part)
    return InboundCandidate(
        rule_id=rule_id,
        rank_key=rank,
        compile_order=order,
        json_predicates=RulePredicateSpec(
            rule_id=rule_id,
            allow_materialization=True,
            group=PredicatesGroup(
                mode='all',
                items=[
                    JsonPredicate(
                        path=pointer_path,
                        rule={
                            '==': [
                                {'var': '@'},
                                value,
                            ]
                        },
                    )
                ],
            ),
        ),
    )


@pytest.mark.asyncio
async def test_inbound_pipeline_matches_rule_with_gzip_decode(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    payload = {'user': {'id': 42, 'name': 'alex'}, 'ok': True}
    raw = json.dumps(payload).encode('utf-8')
    compressed = gzip.compress(raw)

    pipeline = InboundDataPipeline(
        source=_chunked(compressed, size=9),
        candidates=[
            _candidate_eq(rule_id='rule-42', path='user.id', value=42, rank=100, order=0),
            _candidate_eq(rule_id='rule-7', path='user.id', value=7, rank=90, order=1),
        ],
        control_client=_FinalizeControl(),
        content_encoding='gzip',
        content_type='application/json; charset=utf-8',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.SUCCESS
    assert result.matched_rule_ids == ['rule-42']
    assert result.rejected_rule_ids == ['rule-7']
    assert result.hard_failed_rule_ids == []
    assert result.spool.total_bytes == len(raw)


@pytest.mark.asyncio
async def test_inbound_pipeline_matches_rule_with_deflate_decode(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    payload = {'user': {'id': 42, 'name': 'alex'}, 'ok': True}
    raw = json.dumps(payload).encode('utf-8')
    compressed = zlib.compress(raw)

    pipeline = InboundDataPipeline(
        source=_chunked(compressed, size=11),
        candidates=[_candidate_eq(rule_id='rule-42', path='user.id', value=42)],
        control_client=_FinalizeControl(),
        content_encoding='deflate',
        content_type='application/json; charset=utf-8',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.SUCCESS
    assert result.matched_rule_ids == ['rule-42']
    assert result.spool.total_bytes == len(raw)


@pytest.mark.asyncio
async def test_inbound_pipeline_matches_rule_with_brotli_decode(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    payload = {'user': {'id': 42, 'name': 'alex'}, 'ok': True}
    raw = json.dumps(payload).encode('utf-8')
    compressed = brotli.compress(raw)

    pipeline = InboundDataPipeline(
        source=_chunked(compressed, size=13),
        candidates=[_candidate_eq(rule_id='rule-42', path='user.id', value=42)],
        control_client=_FinalizeControl(),
        content_encoding='br',
        content_type='application/json; charset=utf-8',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.SUCCESS
    assert result.matched_rule_ids == ['rule-42']
    assert result.spool.total_bytes == len(raw)


@pytest.mark.asyncio
async def test_inbound_pipeline_fails_for_unsupported_content_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    raw = json.dumps({'user': {'id': 42}}).encode('utf-8')

    pipeline = InboundDataPipeline(
        source=_chunked(raw, size=5),
        candidates=[_candidate_eq(rule_id='rule-42', path='user.id', value=42)],
        control_client=_FinalizeControl(),
        content_encoding='unsupported-encoding',
        content_type='application/json',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.FAILED
    assert result.hard_failed_rule_ids == ['rule-42']
    assert result.failure_reason is not None
    assert 'push_chunk failed with status=4' in result.failure_reason or 'decompression_error' in result.failure_reason


@pytest.mark.asyncio
async def test_inbound_pipeline_fails_when_control_never_finalizes(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    raw = json.dumps({'user': {'id': 42}}).encode('utf-8')

    pipeline = InboundDataPipeline(
        source=_chunked(raw, size=5),
        candidates=[_candidate_eq(rule_id='rule-42', path='user.id', value=42)],
        control_client=_ContinueControl(),
        content_encoding=None,
        content_type='application/json',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.FAILED
    assert 'control loop' in (result.failure_reason or '')


@pytest.mark.asyncio
async def test_inbound_pipeline_supports_nested_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    raw = json.dumps({'user': {'id': 42, 'role': 'qa'}, 'meta': {'active': True}}).encode('utf-8')

    group = PredicatesGroup(
        mode='any',
        items=[
            PredicatesGroup(
                mode='all',
                items=[
                    JsonPredicate(path='/user/id', rule={'==': [{'var': '@'}, 42]}),
                    JsonPredicate(path='/meta/active', rule={'==': [{'var': '@'}, True]}),
                ],
            ),
            JsonPredicate(path='/user/role', rule={'==': [{'var': '@'}, 'admin']}),
        ],
    )

    pipeline = InboundDataPipeline(
        source=_chunked(raw, size=6),
        candidates=[
            InboundCandidate(
                rule_id='rule-branch',
                rank_key=100,
                compile_order=0,
                json_predicates=RulePredicateSpec(rule_id='rule-branch', allow_materialization=True, group=group),
            )
        ],
        control_client=_FinalizeControl(),
        content_encoding=None,
        content_type='application/json',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.SUCCESS
    assert result.matched_rule_ids == ['rule-branch']


@pytest.mark.asyncio
async def test_inbound_pipeline_respects_allow_materialization_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    raw = json.dumps({'user': {'id': 42}}).encode('utf-8')

    materialization_disabled = InboundCandidate(
        rule_id='rule-no-materialize',
        rank_key=200,
        compile_order=0,
        json_predicates=RulePredicateSpec(
            rule_id='rule-no-materialize',
            allow_materialization=False,
            group=PredicatesGroup(mode='all', items=[JsonPredicate(path='/user/id', rule={'==': [{'var': '@'}, 42]})]),
        ),
    )
    materialization_allowed = InboundCandidate(
        rule_id='rule-materialize',
        rank_key=100,
        compile_order=1,
        json_predicates=RulePredicateSpec(
            rule_id='rule-materialize',
            allow_materialization=True,
            group=PredicatesGroup(mode='all', items=[JsonPredicate(path='/user/id', rule={'==': [{'var': '@'}, 42]})]),
        ),
    )

    pipeline = InboundDataPipeline(
        source=_chunked(raw, size=8),
        candidates=[materialization_disabled, materialization_allowed],
        control_client=_FinalizeControl(),
        content_encoding=None,
        content_type='application/json',
    )
    result = await pipeline.run()

    assert result.outcome == PipelineOutcome.SUCCESS
    assert result.matched_rule_ids == ['rule-no-materialize', 'rule-materialize']
    assert result.hard_failed_rule_ids == []


@pytest.mark.asyncio
async def test_inbound_pipeline_fails_when_rust_backend_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)
    raw = json.dumps({'user': {'id': 42}}).encode('utf-8')

    pipeline = InboundDataPipeline(
        source=_chunked(raw, size=5),
        candidates=[_candidate_eq(rule_id='rule-42', path='user.id', value=42)],
        control_client=_FinalizeControl(),
        content_encoding=None,
        content_type='application/json',
        config=InboundDataPipelineConfig(),
    )

    from unittest.mock import patch

    with patch('minow.core.datapipeline.rust_backend.get_rust_datapipeline_lib', return_value=None):
        result = await pipeline.run()
    assert result.outcome == PipelineOutcome.FAILED
    assert result.hard_failed_rule_ids == ['rule-42']
    assert result.failure_reason == 'rust backend is unavailable'
