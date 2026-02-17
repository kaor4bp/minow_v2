from __future__ import annotations

import pytest

from minow.core.http.routing import RouterEngine, RuleStorage
from minow.core.http.schemas.interaction import HttpRequest, HttpSocketAddress
from minow.core.http.schemas.interaction.common import HttpMethod, HttpProtocol
from minow.core.http.schemas.routes.document import HttpSchemaSpec


def _request(*, headers: dict[str, list[str]], query: dict[str, list[str]]) -> HttpRequest:
    return HttpRequest(
        path='/orders',
        socket_address=HttpSocketAddress(host='localhost', port=8000, scheme=HttpProtocol.HTTP),
        method=HttpMethod.GET,
        headers=headers,
        query_params=query,
        body=None,
    )


@pytest.mark.asyncio
async def test_router_strict_map_requires_exact_header_and_query_values() -> None:
    storage = RuleStorage()
    router = RouterEngine(storage)
    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'strict',
                    'match': {
                        'path': '/orders',
                        'headers': {
                            'x-tenant': 'qa',
                            'x-scope': ['read', 'write'],
                        },
                        'query': {
                            'tenant': 'qa',
                            'ids': ['1', '2'],
                        },
                    },
                    'actions': [
                        {'do': 'MOCK', 'response': {'status_code': 200, 'json': {'ok': True}}},
                    ],
                }
            ],
        }
    )
    await storage.replace_schema(schema=schema, version=1)

    ok_decision = await router.route(
        _request(
            headers={'x-tenant': ['qa'], 'x-scope': ['read', 'write']},
            query={'tenant': ['qa'], 'ids': ['1', '2']},
        )
    )
    wrong_order = await router.route(
        _request(
            headers={'x-tenant': ['qa'], 'x-scope': ['write', 'read']},
            query={'tenant': ['qa'], 'ids': ['1', '2']},
        )
    )
    extra_values = await router.route(
        _request(
            headers={'x-tenant': ['qa', 'extra'], 'x-scope': ['read', 'write']},
            query={'tenant': ['qa'], 'ids': ['1', '2', '3']},
        )
    )

    assert ok_decision.selected_route_id == 'strict'
    assert wrong_order.selected_route_id is None
    assert extra_values.selected_route_id is None
