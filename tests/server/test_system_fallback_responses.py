from __future__ import annotations

import httpx
import pytest

from minow.server.app import create_app


@pytest.mark.asyncio
async def test_unmatched_route_uses_system_no_route_response() -> None:
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        response = await client.get('/no-match')

    assert response.status_code == 404
    payload = response.json()
    assert payload['error'] == 'no executable matched route'
    assert payload['routed_route_ids'] == []


@pytest.mark.asyncio
async def test_proxy_route_without_recovery_uses_system_no_actions_response() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    def upstream_network_error(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError('upstream down', request=request)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_network_error))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'proxy_fail',
                'match': {'path': '/search'},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {'set_target': {'scheme': 'https', 'host': 'google.com'}},
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200

        response = await client.get('/search')

    assert response.status_code == 500
    payload = response.json()
    assert payload['error'] == 'route matched but no action produced response'
    assert payload['route_id'] == 'proxy_fail'
    assert isinstance(payload['skip_reasons'], list)
    assert payload['skip_reasons']


@pytest.mark.asyncio
async def test_explicit_route_on_no_actions_skip_uses_system_all_routes_failed() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()
    app.state.http_orchestrator._proxy_http_client = app.state.proxy_http_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'proxy_fail_skip',
                'match': {'path': '/search-skip'},
                'on_no_actions': 'skip',
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {'set_target': {'scheme': 'https', 'host': 'google.com'}},
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200
        response = await client.get('/search-skip')

    assert response.status_code == 502
    payload = response.json()
    assert payload['error'] == 'all executable matched routes failed'
    assert payload['matched_route_ids'] == ['proxy_fail_skip']
