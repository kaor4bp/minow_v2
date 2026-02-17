from __future__ import annotations

import asyncio
import os
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from google.protobuf import struct_pb2

from minow.core.datapipeline.predicates import JsonPredicate, PredicatesGroup, RulePredicateSpec
from minow.core.datapipeline.proto import GroupSpec as ProtoGroupSpec
from minow.core.datapipeline.proto import JsonEvalRequest, JsonEvalResult
from minow.core.datapipeline.proto import JsonMutationSpec as ProtoJsonMutationSpec
from minow.core.datapipeline.proto import JsonOutputSpec as ProtoJsonOutputSpec
from minow.core.datapipeline.proto import PredicateNode as ProtoPredicateNode
from minow.core.datapipeline.proto import PredicateSpec as ProtoPredicateSpec
from minow.core.datapipeline.proto import PredicateSupportReport
from minow.core.datapipeline.proto import RuleSpec as ProtoRuleSpec
from minow.core.datapipeline.rust_dataplane import RustDataPipelineError, get_rust_datapipeline_lib, is_status_ok
from minow.core.datapipeline.types import JsonMatchResult, SpoolResult


@dataclass(slots=True)
class RustInboundRunResult:
    spool: SpoolResult
    match_result: JsonMatchResult
    job_timings_ms: dict[str, float] | None
    failure_reason: str | None = None


_PROTO_RULE_CACHE_LIMIT = max(128, int(os.getenv('MINOW_DATAPIPELINE_PROTO_RULE_CACHE_LIMIT', '4096')))
_PROTO_REQUEST_CACHE_LIMIT = max(64, int(os.getenv('MINOW_DATAPIPELINE_PROTO_REQUEST_CACHE_LIMIT', '2048')))
_PROTO_RULE_CACHE: OrderedDict[tuple[int, str, int, bool], ProtoRuleSpec] = OrderedDict()
_PROTO_REQUEST_BYTES_CACHE: OrderedDict[tuple[tuple[tuple[int, str, int, bool], ...], int], bytes] = OrderedDict()


async def run_rust_inbound(
    *,
    source,
    rule_specs: list[RulePredicateSpec],
    requires_json_matching: bool,
    content_encoding: str | None,
    content_type: str | None,
    spool_memory_limit_bytes: int,
    temp_dir: str | None,
    rust_push_timeout_ms: int,
    max_body_bytes: int | None,
    collect_job_timings: bool,
    max_flat_and_clauses: int,
) -> RustInboundRunResult | None:
    lib = get_rust_datapipeline_lib()
    if lib is None:
        return None

    timings: dict[str, float] | None = {} if collect_job_timings else None

    try:
        with lib.open_session(
            spool_memory_limit=spool_memory_limit_bytes,
            max_body_bytes=max(0, int(max_body_bytes or 0)),
            temp_dir=temp_dir,
            content_encoding=content_encoding,
            content_type=content_type,
        ) as session:
            started = time.perf_counter()
            async for chunk in source:
                status = session.push_chunk(chunk, is_last=False, wait_timeout_ms=rust_push_timeout_ms)
                if not is_status_ok(status):
                    result = _safe_result(session)
                    return RustInboundRunResult(
                        spool=_spool_from_result(session, result),
                        match_result=JsonMatchResult(
                            matched_rule_ids=[],
                            rejected_rule_ids=[],
                            hard_failed_rule_ids=[spec.rule_id for spec in rule_specs],
                        ),
                        job_timings_ms=timings,
                        failure_reason=f'rust push_chunk failed with status={status}',
                    )

            finish_status = session.finish()
            if timings is not None:
                timings['rust_spool'] = (time.perf_counter() - started) * 1000.0
            if not is_status_ok(finish_status):
                result = _safe_result(session)
                return RustInboundRunResult(
                    spool=_spool_from_result(session, result),
                    match_result=JsonMatchResult(
                        matched_rule_ids=[],
                        rejected_rule_ids=[],
                        hard_failed_rule_ids=[spec.rule_id for spec in rule_specs],
                    ),
                    job_timings_ms=timings,
                    failure_reason=f'rust finish failed with status={finish_status}',
                )

            result = _safe_result(session)
            spool = _spool_from_result(session, result)

            status_text = str(result.get('status', 'open')) if isinstance(result, dict) else 'open'
            if status_text == 'error':
                error_code = (
                    str(result.get('error_code'))
                    if isinstance(result, dict) and result.get('error_code')
                    else 'unknown'
                )
                error_message = (
                    str(result.get('error_message'))
                    if isinstance(result, dict) and result.get('error_message') is not None
                    else None
                )
                detail = f'rust session error: {error_code}'
                if error_message:
                    detail = f'{detail}: {error_message}'
                return RustInboundRunResult(
                    spool=spool,
                    match_result=JsonMatchResult(
                        matched_rule_ids=[],
                        rejected_rule_ids=[],
                        hard_failed_rule_ids=[spec.rule_id for spec in rule_specs],
                    ),
                    job_timings_ms=timings,
                    failure_reason=detail,
                )

            if not requires_json_matching:
                return RustInboundRunResult(
                    spool=spool,
                    match_result=JsonMatchResult(
                        matched_rule_ids=[spec.rule_id for spec in rule_specs],
                        rejected_rule_ids=[],
                        hard_failed_rule_ids=[],
                    ),
                    job_timings_ms=timings,
                )

            started_match = time.perf_counter()
            eval_request_payload = _build_eval_request_payload(
                rule_specs=rule_specs,
                max_flat_and_clauses=max_flat_and_clauses,
            )
            eval_status = session.eval_proto_bytes(eval_request_payload)
            eval_result = _safe_eval_proto_result(session)

            if timings is not None:
                timings['rust_match_eval'] = (time.perf_counter() - started_match) * 1000.0

            if not is_status_ok(eval_status):
                parse_error = eval_result.parse_error or f'rust json eval failed with status={eval_status}'
                return RustInboundRunResult(
                    spool=spool,
                    match_result=JsonMatchResult(
                        matched_rule_ids=[],
                        rejected_rule_ids=[],
                        hard_failed_rule_ids=[spec.rule_id for spec in rule_specs],
                        parse_error=parse_error,
                    ),
                    job_timings_ms=timings,
                    failure_reason=parse_error,
                )

            return RustInboundRunResult(
                spool=spool,
                match_result=JsonMatchResult(
                    matched_rule_ids=list(eval_result.matched_rule_ids),
                    rejected_rule_ids=list(eval_result.rejected_rule_ids),
                    hard_failed_rule_ids=list(eval_result.hard_failed_rule_ids),
                    parse_error=eval_result.parse_error or None,
                ),
                job_timings_ms=timings,
            )
    except Exception as exc:
        return RustInboundRunResult(
            spool=SpoolResult(total_bytes=0),
            match_result=JsonMatchResult(),
            job_timings_ms=timings,
            failure_reason=f'rust session failed: {exc}',
        )


def _safe_result(session) -> dict[str, object]:
    try:
        payload = session.result()
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    return {}


def _safe_eval_proto_result(session) -> JsonEvalResult:
    try:
        return session.eval_proto_result()
    except Exception:
        return JsonEvalResult()


def _spool_from_result(session, result: dict[str, object]) -> SpoolResult:
    total_bytes = int(result.get('total_bytes', 0)) if isinstance(result, dict) else 0

    file_path: Path | None = None
    if isinstance(result, dict):
        raw_file_path = result.get('file_path')
        if isinstance(raw_file_path, str) and raw_file_path:
            file_path = Path(raw_file_path)

    in_memory: bytes | None = None
    if file_path is None and isinstance(result, dict):
        in_memory_len = int(result.get('in_memory_len', 0))
        if in_memory_len > 0:
            try:
                in_memory = session.copy_in_memory(size=in_memory_len)
            except RustDataPipelineError:
                in_memory = None

    return SpoolResult(total_bytes=total_bytes, in_memory=in_memory, file_path=file_path)


def _build_eval_request_payload(*, rule_specs: list[RulePredicateSpec], max_flat_and_clauses: int) -> bytes:
    rule_ids_key = tuple((id(rule), rule.rule_id, id(rule.group), rule.allow_materialization) for rule in rule_specs)
    cache_key = (rule_ids_key, int(max_flat_and_clauses))
    cached = _PROTO_REQUEST_BYTES_CACHE.get(cache_key)
    if cached is not None:
        _PROTO_REQUEST_BYTES_CACHE.move_to_end(cache_key)
        return cached

    payload = JsonEvalRequest(
        rules=[_rule_to_proto(rule) for rule in rule_specs],
        max_flat_and_clauses=max_flat_and_clauses,
    ).SerializeToString()

    _PROTO_REQUEST_BYTES_CACHE[cache_key] = payload
    if len(_PROTO_REQUEST_BYTES_CACHE) > _PROTO_REQUEST_CACHE_LIMIT:
        _PROTO_REQUEST_BYTES_CACHE.popitem(last=False)
    return payload


def _rule_to_proto(rule: RulePredicateSpec) -> ProtoRuleSpec:
    cache_key = (id(rule), rule.rule_id, id(rule.group), rule.allow_materialization)
    cached = _PROTO_RULE_CACHE.get(cache_key)
    if cached is not None:
        _PROTO_RULE_CACHE.move_to_end(cache_key)
        return cached

    built = ProtoRuleSpec(
        rule_id=rule.rule_id,
        allow_materialize=rule.allow_materialization,
        group=_group_to_proto(rule.group),
    )
    _PROTO_RULE_CACHE[cache_key] = built
    if len(_PROTO_RULE_CACHE) > _PROTO_RULE_CACHE_LIMIT:
        _PROTO_RULE_CACHE.popitem(last=False)
    return built


def _group_to_proto(group: PredicatesGroup) -> ProtoGroupSpec:
    items: list[ProtoGroupSpec.Item] = []
    for item in group.items:
        if isinstance(item, JsonPredicate):
            predicate = ProtoPredicateNode(
                kind=item.kind,
                path_engine=item.path_engine,
                path=item.path or '',
                rule_engine=item.rule_engine,
            )
            if item.rule is not None:
                predicate.rule.CopyFrom(_python_to_proto_value(item.rule))
            items.append(ProtoGroupSpec.Item(predicate=predicate))
        else:
            items.append(ProtoGroupSpec.Item(group=_group_to_proto(item)))
    mode = ProtoGroupSpec.MODE_ALL if group.mode == 'all' else ProtoGroupSpec.MODE_ANY
    return ProtoGroupSpec(mode=mode, items=items)


async def mutate_json_body_via_rust(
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
    return await asyncio.to_thread(
        _mutate_json_body_sync,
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


def _mutate_json_body_sync(
    *,
    spool: SpoolResult,
    body_ops: dict[str, object],
    content_type: str | None,
    output_content_encoding: str | None,
    output_charset: str | None,
    spool_memory_limit_bytes: int,
    temp_dir: str | None,
    rust_push_timeout_ms: int,
    max_body_bytes: int | None,
) -> bytes:
    lib = get_rust_datapipeline_lib()
    if lib is None:
        raise RuntimeError('rust datapipeline library is unavailable')

    cleanup_session_file: Path | None = None
    mutated_payload = b''
    try:
        with lib.open_session(
            spool_memory_limit=spool_memory_limit_bytes,
            max_body_bytes=max(0, int(max_body_bytes or 0)),
            temp_dir=temp_dir,
            content_encoding=None,
            content_type=content_type,
        ) as session:
            for chunk in _iter_spool_chunks_sync(spool):
                status = session.push_chunk(chunk, is_last=False, wait_timeout_ms=rust_push_timeout_ms)
                if not is_status_ok(status):
                    raise RuntimeError(f'rust push_chunk failed with status={status}')

            finish_status = session.finish()
            if not is_status_ok(finish_status):
                raise RuntimeError(f'rust finish failed with status={finish_status}')

            mutation = ProtoJsonMutationSpec()
            for key, value in body_ops.items():
                mutation.set[key].CopyFrom(_python_to_proto_value(value))

            output = None
            if output_content_encoding is not None or output_charset is not None:
                output = ProtoJsonOutputSpec(
                    content_encoding=output_content_encoding or '',
                    charset=output_charset or '',
                )

            eval_status = session.eval_proto_bytes(
                JsonEvalRequest(
                    rules=[],
                    mutation=mutation,
                    output=output,
                ).SerializeToString()
            )
            eval_result = _safe_eval_proto_result(session)
            if not is_status_ok(eval_status):
                reason = eval_result.parse_error or f'rust json eval failed with status={eval_status}'
                raise RuntimeError(reason)

            mutated_len = session.mutated_len()
            if mutated_len > 0:
                mutated_payload = session.copy_mutated(size=mutated_len)

            cleanup_session_file = _extract_session_file_path(_safe_result(session))
    finally:
        if cleanup_session_file is not None:
            try:
                cleanup_session_file.unlink(missing_ok=True)
            except Exception:
                pass

    return mutated_payload


def _iter_spool_chunks_sync(spool: SpoolResult, chunk_size: int = 64 * 1024):
    if spool.in_memory is not None:
        data = spool.in_memory
        for offset in range(0, len(data), chunk_size):
            yield data[offset : offset + chunk_size]
        return

    if spool.file_path is None:
        return

    with spool.file_path.open('rb') as fp:
        while True:
            chunk = fp.read(chunk_size)
            if not chunk:
                break
            yield chunk


def _extract_session_file_path(result: dict[str, object]) -> Path | None:
    raw_file_path = result.get('file_path')
    if isinstance(raw_file_path, str) and raw_file_path:
        return Path(raw_file_path)
    return None


def _python_to_proto_value(value: object) -> struct_pb2.Value:
    out = struct_pb2.Value()
    if value is None:
        out.null_value = struct_pb2.NullValue.NULL_VALUE
        return out
    if isinstance(value, bool):
        out.bool_value = value
        return out
    if isinstance(value, int) and not isinstance(value, bool):
        out.number_value = float(value)
        return out
    if isinstance(value, float):
        out.number_value = value
        return out
    if isinstance(value, str):
        out.string_value = value
        return out
    if isinstance(value, list):
        out.list_value.CopyFrom(struct_pb2.ListValue(values=[_python_to_proto_value(item) for item in value]))
        return out
    if isinstance(value, dict):
        struct_value = struct_pb2.Struct()
        for key, item in value.items():
            struct_value.fields[str(key)].CopyFrom(_python_to_proto_value(item))
        out.struct_value.CopyFrom(struct_value)
        return out
    out.string_value = str(value)
    return out


def test_predicate_support_via_rust(spec: ProtoPredicateSpec) -> PredicateSupportReport:
    lib = get_rust_datapipeline_lib()
    if lib is None:
        return PredicateSupportReport(
            supported=False,
            streaming_safe=False,
            requires_materialize=False,
            error_code='rust_backend_unavailable',
            error_message='rust datapipeline library is unavailable',
        )
    return lib.test_predicate_proto(spec)
