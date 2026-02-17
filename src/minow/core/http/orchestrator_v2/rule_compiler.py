from __future__ import annotations

from dataclasses import dataclass, field

from minow.core.datapipeline import InboundCandidate, JsonPredicate, PredicatesGroup, RulePredicateSpec
from minow.core.http.orchestrator_v2.models import RuleCompileIssue
from minow.core.http.routing import RoutingDecision
from minow.core.http.schemas.routes.document import HttpRouteSpec
from minow.core.schemas.predicates import BodyPredicateGroupSpec, JsonBodyPredicateSpec


@dataclass(slots=True)
class CompiledInboundRouteSet:
    candidates: list[InboundCandidate] = field(default_factory=list)
    unsupported_route_ids: list[str] = field(default_factory=list)
    issues: list[RuleCompileIssue] = field(default_factory=list)


class HttpToDataRuleCompiler:
    def __init__(self) -> None:
        self._cached_snapshot_version: int | None = None
        self._cached_specs: dict[str, RulePredicateSpec] = {}
        self._cached_issues: dict[str, str] = {}

    def warmup(self, *, snapshot_version: int, routes_by_id: dict[str, HttpRouteSpec]) -> None:
        self._ensure_cached(snapshot_version=snapshot_version, routes_by_id=routes_by_id)

    def compile(
        self,
        routing: RoutingDecision,
        routes_by_id: dict[str, HttpRouteSpec],
        *,
        snapshot_version: int | None = None,
    ) -> CompiledInboundRouteSet:
        version = snapshot_version if snapshot_version is not None else -1
        self._ensure_cached(snapshot_version=version, routes_by_id=routes_by_id)

        result = CompiledInboundRouteSet()

        for compile_order, matched in enumerate(routing.candidates):
            route = routes_by_id.get(matched.route_id)
            if route is None:
                result.issues.append(RuleCompileIssue(route_id=matched.route_id, reason='route not found in snapshot'))
                continue

            issue = self._cached_issues.get(matched.route_id)
            if issue is not None:
                result.unsupported_route_ids.append(matched.route_id)
                result.issues.append(RuleCompileIssue(route_id=matched.route_id, reason=issue))
                continue

            compiled_spec = self._cached_specs.get(matched.route_id)
            if compiled_spec is None:
                result.issues.append(
                    RuleCompileIssue(route_id=matched.route_id, reason='compiled predicates are missing in cache')
                )
                continue

            result.candidates.append(
                InboundCandidate(
                    rule_id=matched.route_id,
                    rank_key=-matched.route_rank,
                    compile_order=compile_order,
                    json_predicates=compiled_spec,
                )
            )

        return result

    def _ensure_cached(self, *, snapshot_version: int, routes_by_id: dict[str, HttpRouteSpec]) -> None:
        if self._cached_snapshot_version == snapshot_version:
            return

        specs: dict[str, RulePredicateSpec] = {}
        issues: dict[str, str] = {}

        for route_id, route in routes_by_id.items():
            body_predicates = route.match.body
            if body_predicates is None:
                specs[route_id] = RulePredicateSpec(
                    rule_id=route_id,
                    allow_materialization=True,
                    group=PredicatesGroup(mode='all', items=[]),
                )
                continue

            try:
                compiled_group = _compile_body_group(
                    mode=body_predicates.mode,
                    nodes=list(body_predicates.predicates),
                )
            except ValueError as exc:
                issues[route_id] = str(exc)
                continue

            specs[route_id] = RulePredicateSpec(
                rule_id=route_id,
                allow_materialization=body_predicates.allow_materialization,
                group=compiled_group,
            )

        self._cached_snapshot_version = snapshot_version
        self._cached_specs = specs
        self._cached_issues = issues


def _compile_body_group(*, mode: str, nodes: list[object]) -> PredicatesGroup:
    items: list[JsonPredicate | PredicatesGroup] = []
    for node in nodes:
        if isinstance(node, JsonBodyPredicateSpec):
            items.append(_compile_json_predicate(node))
            continue
        if isinstance(node, BodyPredicateGroupSpec):
            nested = _compile_body_group(mode=node.mode, nodes=list(node.predicates))
            items.append(nested)
            continue
        kind = getattr(node, 'kind', type(node).__name__)
        raise ValueError(f'unsupported body predicate kind in inbound compiler: {kind}')
    return PredicatesGroup(mode='any' if mode == 'any' else 'all', items=items)


def _compile_json_predicate(node: JsonBodyPredicateSpec) -> JsonPredicate | PredicatesGroup:
    return JsonPredicate(
        kind=node.kind,
        path_engine=node.path_engine,
        path=node.path,
        rule_engine=node.rule_engine,
        rule=node.rule,
    )
