from __future__ import annotations

import minow.core.http.orchestrator_v2.rule_compiler as rc
from minow.core.http.routing.models import CandidateMatch
from minow.core.http.routing.router_engine import RoutingDecision
from minow.core.http.schemas.routes.document import HttpRouteSpec


def _route_with_json_body(route_id: str) -> HttpRouteSpec:
    return HttpRouteSpec.model_validate(
        {
            'id': route_id,
            'match': {
                'path': f'/{route_id}',
                'body': {
                    'allow_materialization': True,
                    'predicates': [
                        {
                            'kind': 'json',
                            'path_engine': 'JSONPointer',
                            'path': '/user/id',
                            'rule_engine': 'JsonLogic',
                            'rule': {'==': [{'var': '@'}, 42]},
                        }
                    ],
                },
            },
            'actions': [
                {
                    'do': 'MOCK',
                    'response': {'status_code': 200, 'json': {'ok': True}},
                }
            ],
        }
    )


def test_rule_compiler_compiles_once_per_snapshot_version(monkeypatch) -> None:
    original = rc._compile_body_group
    calls: dict[str, int] = {'count': 0}

    def _wrapped(*args, **kwargs):
        calls['count'] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(rc, '_compile_body_group', _wrapped)

    compiler = rc.HttpToDataRuleCompiler()
    routes_by_id = {'r1': _route_with_json_body('r1')}
    routing = RoutingDecision(
        snapshot_version=10,
        candidates=(CandidateMatch(route_id='r1', route_rank=0),),
        listen_tap_ids=tuple(),
    )

    first = compiler.compile(routing, routes_by_id, snapshot_version=10)
    second = compiler.compile(routing, routes_by_id, snapshot_version=10)

    assert first.candidates
    assert second.candidates
    assert calls['count'] == 1

    third = compiler.compile(routing, routes_by_id, snapshot_version=11)
    assert third.candidates
    assert calls['count'] == 2
