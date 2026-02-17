from __future__ import annotations

import pytest

from minow.core.http.routing import RouterEngine, RuleStorage
from minow.core.http.schemas.interaction import HttpRequest, HttpSocketAddress
from minow.core.http.schemas.interaction.common import HttpMethod, HttpProtocol
from minow.core.http.schemas.routes.document import HttpSchemaSpec


def _request(
    *, path: str, method: HttpMethod = HttpMethod.GET, headers: dict[str, list[str]] | None = None
) -> HttpRequest:
    return HttpRequest(
        path=path,
        socket_address=HttpSocketAddress(host='localhost', port=8080, scheme=HttpProtocol.HTTPS),
        method=method,
        headers=headers or {},
        query_params={},
        body=None,
    )


@pytest.mark.asyncio
async def test_router_engine_returns_candidates_in_deterministic_order() -> None:
    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'exact',
                    'match': {'path': '= /api/orders/42'},
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200}}],
                },
                {
                    'id': 'regex',
                    'match': {'path': '~ ^/api/orders/.*$'},
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200}}],
                },
                {
                    'id': 'prefix',
                    'match': {'path': '^~ /api/orders/'},
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200}}],
                },
            ],
        }
    )

    storage = RuleStorage()
    await storage.replace_schema(schema=schema, version=1)
    router = RouterEngine(storage)

    decision = await router.route(_request(path='/api/orders/42'))

    assert decision.snapshot_version == 1
    assert [c.route_id for c in decision.candidates] == ['exact', 'prefix', 'regex']


@pytest.mark.asyncio
async def test_router_engine_filters_by_header_strict_map() -> None:
    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'json_only',
                    'match': {
                        'path': '/api/payments',
                        'method': ['POST'],
                        'headers': {'content-type': 'application/json'},
                    },
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200}}],
                },
                {
                    'id': 'fallback',
                    'match': {'path': '/api/payments', 'method': ['POST']},
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200}}],
                },
            ],
        }
    )

    storage = RuleStorage()
    await storage.replace_schema(schema=schema, version=2)
    router = RouterEngine(storage)

    decision_1 = await router.route(_request(path='/api/payments', method=HttpMethod.POST))
    assert [c.route_id for c in decision_1.candidates] == ['fallback']

    decision_2 = await router.route(
        _request(
            path='/api/payments',
            method=HttpMethod.POST,
            headers={'content-type': ['application/json']},
        )
    )
    assert [c.route_id for c in decision_2.candidates] == ['json_only', 'fallback']


@pytest.mark.asyncio
async def test_router_engine_route_with_snapshot_is_consistent() -> None:
    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'snapshot_route',
                    'match': {'path': '/api/snapshot'},
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200}}],
                }
            ],
        }
    )

    storage = RuleStorage()
    await storage.replace_schema(schema=schema, version=5)
    router = RouterEngine(storage)

    decision, snapshot = await router.route_with_snapshot(_request(path='/api/snapshot'))

    assert decision.snapshot_version == snapshot.version == 5
    assert [c.route_id for c in decision.candidates] == ['snapshot_route']
    assert [route.id for route in snapshot.rules_schema.routes] == ['snapshot_route']
