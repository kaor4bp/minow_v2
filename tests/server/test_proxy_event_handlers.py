from __future__ import annotations

import httpx
import pytest

from minow.server.app import create_app


@pytest.mark.asyncio
async def test_proxy_on_timeout_skip_continues_to_next_action() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    def upstream_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout('timeout', request=request)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_timeout))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'route_timeout_skip',
                'match': {'path': '/timeout-skip'},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {'set_target': {'scheme': 'https', 'host': 'upstream.local'}},
                        'on_timeout': 'skip',
                    },
                    {
                        'do': 'MOCK',
                        'response': {'status_code': 200, 'json': {'ok': True, 'source': 'fallback'}},
                    },
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200
        response = await client.get('/timeout-skip')

    assert response.status_code == 200
    assert response.json() == {'ok': True, 'source': 'fallback'}


@pytest.mark.asyncio
async def test_proxy_on_timeout_action_id_executes_catalog_action() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    def upstream_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout('timeout', request=request)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_timeout))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'actions_catalog': {
            'timeout_recovery': {
                'do': 'MOCK',
                'response': {'status_code': 200, 'json': {'ok': True, 'source': 'catalog'}},
            }
        },
        'routes': [
            {
                'id': 'route_timeout_ref',
                'match': {'path': '/timeout-ref'},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {'set_target': {'scheme': 'https', 'host': 'upstream.local'}},
                        'on_timeout': 'timeout_recovery',
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200
        response = await client.get('/timeout-ref')

    assert response.status_code == 200
    assert response.json() == {'ok': True, 'source': 'catalog'}


@pytest.mark.asyncio
async def test_proxy_on_timeout_inline_action_is_supported() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    def upstream_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout('timeout', request=request)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_timeout))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'route_timeout_inline',
                'match': {'path': '/timeout-inline'},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {'set_target': {'scheme': 'https', 'host': 'upstream.local'}},
                        'on_timeout': {
                            'do': 'MOCK',
                            'response': {'status_code': 200, 'json': {'ok': True, 'source': 'inline'}},
                        },
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200
        response = await client.get('/timeout-inline')

    assert response.status_code == 200
    assert response.json() == {'ok': True, 'source': 'inline'}


@pytest.mark.asyncio
async def test_proxy_on_disconnect_defaults_to_drop_request() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    def upstream_disconnect(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadError('disconnect', request=request)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_disconnect))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'route_disconnect',
                'match': {'path': '/disconnect'},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {'set_target': {'scheme': 'https', 'host': 'upstream.local'}},
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200
        response = await client.get('/disconnect')

    assert response.status_code == 444
