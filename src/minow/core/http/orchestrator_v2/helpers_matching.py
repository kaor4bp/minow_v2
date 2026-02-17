from __future__ import annotations

import re
from typing import Any

import httpx

from minow.core.datapipeline import InboundCandidate, JsonPredicate, PredicatesGroup, RulePredicateSpec
from minow.core.http.schemas.routes.matcher import KeyValueMatcherSpec, StatusCodeMatcherSpec
from minow.core.schemas.predicates import BodyPredicateGroupSpec, JsonBodyPredicateSpec


def match_status_code(status_code: int, matcher: StatusCodeMatcherSpec) -> bool:
    if matcher.eq is not None and status_code != matcher.eq:
        return False
    if matcher.ne is not None and status_code == matcher.ne:
        return False
    if matcher.gt is not None and not (status_code > matcher.gt):
        return False
    if matcher.gte is not None and not (status_code >= matcher.gte):
        return False
    if matcher.lt is not None and not (status_code < matcher.lt):
        return False
    if matcher.lte is not None and not (status_code <= matcher.lte):
        return False
    if matcher.in_ is not None and status_code not in matcher.in_:
        return False
    if matcher.not_in is not None and status_code in matcher.not_in:
        return False
    return True


def match_response_header(headers: httpx.Headers, matcher: KeyValueMatcherSpec) -> bool:
    values = headers.get_list(matcher.key)
    if matcher.exact is not None:
        if isinstance(matcher.exact, list):
            return values == matcher.exact
        return len(values) == 1 and values[0] == matcher.exact
    if matcher.exists is True:
        return bool(values)
    if matcher.not_exists is True:
        return not values
    if not values:
        return False

    in_set = {str(item) for item in matcher.in_} if matcher.in_ is not None else None
    not_in_set = {str(item) for item in matcher.not_in} if matcher.not_in is not None else None

    for value in values:
        if matcher.eq is not None and value != str(matcher.eq):
            continue
        if matcher.ne is not None and value == str(matcher.ne):
            continue
        if matcher.contains is not None and matcher.contains not in value:
            continue
        if matcher.regex is not None and re.fullmatch(matcher.regex, value) is None:
            continue
        if in_set is not None and value not in in_set:
            continue
        if not_in_set is not None and value in not_in_set:
            continue
        return True

    return False


def compile_response_body_candidate(*, route_id: str, matcher: Any) -> InboundCandidate | str:
    try:
        group = _compile_body_group(mode=matcher.mode, nodes=list(matcher.predicates))
    except ValueError as exc:
        return str(exc)

    return InboundCandidate(
        rule_id=route_id,
        rank_key=0,
        compile_order=0,
        json_predicates=RulePredicateSpec(
            rule_id=route_id,
            allow_materialization=matcher.allow_materialization,
            group=group,
        ),
    )


def _compile_body_group(*, mode: str, nodes: list[object]) -> PredicatesGroup:
    items: list[JsonPredicate | PredicatesGroup] = []
    for node in nodes:
        if isinstance(node, JsonBodyPredicateSpec):
            items.append(
                JsonPredicate(
                    kind=node.kind,
                    path_engine=node.path_engine,
                    path=node.path,
                    rule_engine=node.rule_engine,
                    rule=node.rule,
                )
            )
            continue
        if isinstance(node, BodyPredicateGroupSpec):
            items.append(_compile_body_group(mode=node.mode, nodes=list(node.predicates)))
            continue
        kind = getattr(node, 'kind', type(node).__name__)
        raise ValueError(f'unsupported response body predicate kind: {kind}')
    return PredicatesGroup(mode='any' if mode == 'any' else 'all', items=items)
