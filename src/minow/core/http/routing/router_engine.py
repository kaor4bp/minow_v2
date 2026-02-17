from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ConfigDict

from minow.core.bases.base_schema import BaseSchema
from minow.core.http.routing.models import CandidateMatch, RuleSnapshot
from minow.core.http.routing.rule_storage import RuleStorage
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.document import HttpListenTapSpec, HttpRouteSpec
from minow.core.http.schemas.routes.matcher import KeyValueMatcherSpec


class RoutingDecision(BaseSchema):
    model_config = ConfigDict(frozen=True)

    snapshot_version: int
    candidates: tuple[CandidateMatch, ...]
    listen_tap_ids: tuple[str, ...] = tuple()

    @property
    def selected_route_id(self) -> str | None:
        if not self.candidates:
            return None
        return self.candidates[0].route_id


@dataclass(slots=True, frozen=True)
class _PathMatcher:
    route_rank: int
    kind: str
    pattern: str


class RouterEngine:
    """Router over schema routes with deterministic ranking."""

    def __init__(self, storage: RuleStorage) -> None:
        self._storage = storage

    async def route(self, request: HttpRequest) -> RoutingDecision:
        decision, _ = await self.route_with_snapshot(request)
        return decision

    async def route_with_snapshot(self, request: HttpRequest) -> tuple[RoutingDecision, RuleSnapshot]:
        snapshot = await self._storage.get_snapshot()

        ranked: list[tuple[int, int, int, CandidateMatch]] = []
        listen_tap_ids: list[str] = []

        for compile_order, route in enumerate(snapshot.rules_schema.routes):
            if not _match_request(route.match, request):
                continue
            path_matcher = _parse_path_matcher(route.match.path)
            prefix_weight = -len(path_matcher.pattern) if path_matcher.kind in {'prefix', 'priority_prefix'} else 0
            ranked.append(
                (
                    path_matcher.route_rank,
                    prefix_weight,
                    compile_order,
                    CandidateMatch(route_id=route.id, route_rank=path_matcher.route_rank),
                )
            )

        for tap in snapshot.rules_schema.listen_taps:
            if _match_request(tap.match, request):
                listen_tap_ids.append(tap.id)

        ranked.sort(key=lambda item: (item[0], item[1], item[2]))
        candidates = tuple(item[3] for item in ranked)

        return (
            RoutingDecision(
                snapshot_version=snapshot.version,
                candidates=candidates,
                listen_tap_ids=tuple(listen_tap_ids),
            ),
            snapshot,
        )

    async def get_route(self, route_id: str) -> HttpRouteSpec | None:
        snapshot = await self._storage.get_snapshot()
        for route in snapshot.rules_schema.routes:
            if route.id == route_id:
                return route
        return None

    async def get_listen_tap(self, tap_id: str) -> HttpListenTapSpec | None:
        snapshot = await self._storage.get_snapshot()
        for tap in snapshot.rules_schema.listen_taps:
            if tap.id == tap_id:
                return tap
        return None


def _parse_path_matcher(raw_path: str) -> _PathMatcher:
    path = raw_path.strip()
    if path.startswith('= '):
        return _PathMatcher(route_rank=0, kind='exact', pattern=path[2:].strip())
    if path.startswith('^~ '):
        return _PathMatcher(route_rank=1, kind='priority_prefix', pattern=path[3:].strip())
    if path.startswith('~* '):
        return _PathMatcher(route_rank=2, kind='regex_i', pattern=path[3:].strip())
    if path.startswith('~ '):
        return _PathMatcher(route_rank=2, kind='regex', pattern=path[1:].strip())
    return _PathMatcher(route_rank=3, kind='prefix', pattern=path)


def _match_request(matcher: Any, request: HttpRequest) -> bool:
    if request.socket_address is None:
        return False

    if matcher.method is not None:
        if isinstance(matcher.method, str):
            methods = {matcher.method}
        else:
            methods = set(matcher.method)
        if request.method.value not in methods:
            return False

    path_matcher = _parse_path_matcher(matcher.path)
    if not _match_path(path_matcher, request.path):
        return False

    if not _match_kv_predicates(matcher.headers, request.headers):
        return False
    if not _match_kv_predicates(matcher.query, request.query_params):
        return False

    # Body predicates are evaluated later by DataPipeline.
    return True


def _match_path(matcher: _PathMatcher, path: str) -> bool:
    if matcher.kind == 'exact':
        return path == matcher.pattern
    if matcher.kind in {'prefix', 'priority_prefix'}:
        return path.startswith(matcher.pattern)
    if matcher.kind == 'regex':
        return re.fullmatch(matcher.pattern, path) is not None
    if matcher.kind == 'regex_i':
        return re.fullmatch(matcher.pattern, path, flags=re.IGNORECASE) is not None
    return False


def _match_kv_predicates(predicates: list[KeyValueMatcherSpec], fact_data: dict[str, list[str]]) -> bool:
    for predicate in predicates:
        if not _single_kv_predicate_match(predicate, fact_data):
            return False
    return True


def _single_kv_predicate_match(predicate: KeyValueMatcherSpec, fact_data: dict[str, list[str]]) -> bool:
    values = fact_data.get(predicate.key, [])

    if predicate.exact is not None:
        if isinstance(predicate.exact, list):
            return values == predicate.exact
        return len(values) == 1 and values[0] == predicate.exact

    if predicate.exists is True:
        return bool(values)
    if predicate.not_exists is True:
        return not values

    if not values:
        return False

    return any(_match_value(value, predicate) for value in values)


def _match_value(value: str, predicate: KeyValueMatcherSpec) -> bool:
    if predicate.eq is not None:
        return _compare_value(value, predicate.eq, op='eq')
    if predicate.ne is not None:
        return _compare_value(value, predicate.ne, op='ne')
    if predicate.gt is not None:
        return _compare_value(value, predicate.gt, op='gt')
    if predicate.gte is not None:
        return _compare_value(value, predicate.gte, op='gte')
    if predicate.lt is not None:
        return _compare_value(value, predicate.lt, op='lt')
    if predicate.lte is not None:
        return _compare_value(value, predicate.lte, op='lte')
    if predicate.in_ is not None:
        return any(_compare_value(value, item, op='eq') for item in predicate.in_)
    if predicate.not_in is not None:
        return all(not _compare_value(value, item, op='eq') for item in predicate.not_in)
    if predicate.contains is not None:
        return predicate.contains in value
    if predicate.regex is not None:
        return re.fullmatch(predicate.regex, value) is not None
    return False


def _compare_value(raw_value: str, operand: Any, *, op: str) -> bool:
    try:
        left = _coerce_to_operand_type(raw_value, operand)
    except (TypeError, ValueError):
        return False

    if op == 'eq':
        return left == operand
    if op == 'ne':
        return left != operand
    if op == 'gt':
        return left > operand
    if op == 'gte':
        return left >= operand
    if op == 'lt':
        return left < operand
    if op == 'lte':
        return left <= operand
    return False


def _coerce_to_operand_type(raw_value: str, operand: Any) -> Any:
    if isinstance(operand, bool):
        normalized = raw_value.strip().lower()
        if normalized in {'true', '1', 'yes'}:
            return True
        if normalized in {'false', '0', 'no'}:
            return False
        raise ValueError(f'cannot parse bool from {raw_value!r}')

    if isinstance(operand, int) and not isinstance(operand, bool):
        return int(raw_value.strip())

    if isinstance(operand, float):
        return float(raw_value.strip())

    return raw_value
