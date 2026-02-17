from __future__ import annotations

import json

import pytest
from google.protobuf import struct_pb2

from minow.core.datapipeline import GLOBAL_RUST_DATAPIPELINE_FACADE
from minow.core.datapipeline.facade import RustInboundFacadeConfig
from minow.core.datapipeline.predicates import JsonPredicate, PredicatesGroup, RulePredicateSpec
from minow.core.datapipeline.proto import GroupSpec, JsonEvalRequest, PredicateNode, PredicateSpec, RuleSpec
from minow.core.datapipeline.rust_dataplane import get_rust_datapipeline_lib, is_status_ok


async def _chunked(data: bytes, size: int = 8):
    for offset in range(0, len(data), size):
        yield data[offset : offset + size]


def _require_rust_available(monkeypatch: pytest.MonkeyPatch) -> None:
    if get_rust_datapipeline_lib() is None:
        pytest.skip('rust datapipeline library is unavailable in test environment')


def _number_value(value: float) -> struct_pb2.Value:
    payload = struct_pb2.Value()
    payload.number_value = value
    return payload


@pytest.mark.asyncio
async def test_proto_eval_contract_matches_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)

    lib = get_rust_datapipeline_lib()
    assert lib is not None
    with lib.open_session(
        spool_memory_limit=2 * 1024 * 1024,
        max_body_bytes=0,
        temp_dir=None,
        content_encoding=None,
        content_type='application/json; charset=utf-8',
    ) as session:
        raw = json.dumps({'user': {'id': 42}}).encode('utf-8')
        for offset in range(0, len(raw), 5):
            status = session.push_chunk(raw[offset : offset + 5], is_last=False, wait_timeout_ms=30_000)
            assert is_status_ok(status)
        assert is_status_ok(session.finish())

        eval_request = JsonEvalRequest(
            rules=[
                RuleSpec(
                    rule_id='rule-42',
                    allow_materialize=True,
                    group=GroupSpec(
                        mode=GroupSpec.MODE_ALL,
                        items=[
                            GroupSpec.Item(
                                predicate=PredicateNode(
                                    kind='json',
                                    path_engine='JSONPointer',
                                    path='/user/id',
                                    rule_engine='JsonLogic',
                                    rule=struct_pb2.Value(
                                        struct_value=struct_pb2.Struct(
                                            fields={
                                                '==': struct_pb2.Value(
                                                    list_value=struct_pb2.ListValue(
                                                        values=[
                                                            struct_pb2.Value(
                                                                struct_value=struct_pb2.Struct(
                                                                    fields={'var': struct_pb2.Value(string_value='@')}
                                                                )
                                                            ),
                                                            _number_value(42.0),
                                                        ]
                                                    )
                                                )
                                            }
                                        )
                                    ),
                                )
                            )
                        ],
                    ),
                )
            ]
        )
        eval_status = session.eval_proto(eval_request)
        assert is_status_ok(eval_status)

        eval_result = session.eval_proto_result()
        assert list(eval_result.matched_rule_ids) == ['rule-42']
        assert list(eval_result.rejected_rule_ids) == []
        assert eval_result.parse_error == ''


def test_proto_test_predicate_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)

    supported = GLOBAL_RUST_DATAPIPELINE_FACADE.test_predicate(
        spec=PredicateSpec(
            kind='json',
            path_engine='JSONPointer',
            path='/items/0/value',
            rule_engine='JsonLogic',
        )
    )
    assert supported.supported is True
    assert supported.streaming_safe is True
    assert supported.requires_materialize is False

    wildcard = GLOBAL_RUST_DATAPIPELINE_FACADE.test_predicate(
        spec=PredicateSpec(
            kind='json',
            path_engine='JSONPointer',
            path='/items/*/value',
            rule_engine='JsonLogic',
        )
    )
    assert wildcard.supported is True
    assert wildcard.streaming_safe is False
    assert wildcard.requires_materialize is True

    unsupported = GLOBAL_RUST_DATAPIPELINE_FACADE.test_predicate(
        spec=PredicateSpec(
            kind='xml',
            path_engine='XPath',
            path='/items/item[1]/value',
            rule_engine='JsonLogic',
        )
    )
    assert unsupported.supported is False
    assert unsupported.error_code != ''


@pytest.mark.asyncio
async def test_run_handle_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)

    raw = json.dumps({'user': {'id': 42}}).encode('utf-8')
    rule = RulePredicateSpec(
        rule_id='rule-42',
        allow_materialization=True,
        group=PredicatesGroup(
            mode='all',
            items=[
                JsonPredicate(
                    path='/user/id',
                    rule={'==': [{'var': '@'}, 42]},
                )
            ],
        ),
    )

    handle = GLOBAL_RUST_DATAPIPELINE_FACADE.run_inbound(
        source=_chunked(raw, size=5),
        rule_specs=[rule],
        requires_json_matching=True,
        config=RustInboundFacadeConfig(
            content_encoding=None,
            content_type='application/json; charset=utf-8',
            spool_memory_limit_bytes=2 * 1024 * 1024,
            temp_dir=None,
            rust_push_timeout_ms=30_000,
            max_body_bytes=None,
            collect_job_timings=False,
            max_flat_and_clauses=2048,
        ),
    )

    winners = [item.rule_id async for item in handle.iter_win_candidates()]
    spool = await handle.wait_until_spool()
    result = await handle.wait_until_finished()

    assert winners == ['rule-42']
    assert spool.total_bytes == len(raw)
    assert result is not None
    assert result.match_result.matched_rule_ids == ['rule-42']
