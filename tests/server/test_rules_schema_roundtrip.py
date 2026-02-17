from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from minow.server.app import create_app


def test_rules_schema_roundtrip_is_compact_and_valid() -> None:
    app = create_app()
    with TestClient(app) as client:
        source_schema = {
            'schema_version': 3,
            'settings': {},
            'datasets': {},
            'state_machines': {},
            'mutators': {},
            'actions_catalog': {},
            'routes': [
                {
                    'id': 'uhihhi',
                    'match': {'path': '/'},
                    'actions': [
                        {
                            'do': 'PROXY',
                            'request_modify': {
                                'set_target': {
                                    'scheme': 'https',
                                    'host': 'gitlab.trgdev.com',
                                    'port': 443,
                                }
                            },
                            'on_timeout': {
                                'do': 'MOCK',
                                'response': {'status_code': 504, 'json': {'error': 'timeout'}},
                            },
                            'on_tls_error': {
                                'do': 'MOCK',
                                'response': {'status_code': 525, 'json': {'error': 'tls'}},
                            },
                        }
                    ],
                }
            ],
            'listen_taps': [],
        }
        replace_resp = client.post('/minow/admin/rules/replace', params={'version': 1}, json=source_schema)
        assert replace_resp.status_code == 200

        load_resp = client.get('/minow/admin/rules')
        assert load_resp.status_code == 200
        payload = load_resp.json()
        schema = payload['schema']

        action = schema['routes'][0]['actions'][0]
        assert action['do'] == 'PROXY'
        assert 'patch_cors' not in action
        assert schema['routes'][0]['match'] == {'path': '/'}
        assert 'json_body' not in str(schema)

        roundtrip_resp = client.post('/minow/admin/rules/replace', params={'version': 2}, json=schema)
        assert roundtrip_resp.status_code == 200


@pytest.mark.asyncio
async def test_proxy_set_target_port_null_removes_explicit_port() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    observed: dict[str, str] = {}

    def upstream_handler(request: httpx.Request) -> httpx.Response:
        observed['url'] = str(request.url)
        return httpx.Response(
            status_code=200,
            headers={'content-type': 'application/json'},
            stream=httpx.ByteStream(b'{"ok":true}'),
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client
    try:
        schema = {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'proxy_clear_port',
                    'match': {'path': '/search'},
                    'actions': [
                        {
                            'do': 'PROXY',
                            'request_modify': {
                                'set_target': {
                                    'scheme': 'https',
                                    'host': 'google.com',
                                    'port': None,
                                }
                            },
                        }
                    ],
                }
            ],
        }

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            replace_resp = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
            assert replace_resp.status_code == 200

            load_resp = await client.get('/minow/admin/rules')
            assert load_resp.status_code == 200
            loaded_schema = load_resp.json()['schema']
            assert loaded_schema['routes'][0]['actions'][0]['request_modify']['set_target']['port'] is None

            response = await client.get('/search')
            assert response.status_code == 200
            assert response.json() == {'ok': True}

        assert observed['url'] == 'https://google.com/search'
    finally:
        await app.state.proxy_http_client.aclose()


@pytest.mark.asyncio
async def test_root_path_prefix_rule_matches_nested_paths() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    observed: dict[str, str] = {}

    def upstream_handler(request: httpx.Request) -> httpx.Response:
        observed['url'] = str(request.url)
        return httpx.Response(
            status_code=200,
            headers={'content-type': 'application/json'},
            stream=httpx.ByteStream(b'{"ok":true}'),
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client
    try:
        schema = {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'proxy_root',
                    'match': {'path': '/'},
                    'actions': [
                        {
                            'do': 'PROXY',
                            'request_modify': {
                                'set_target': {
                                    'scheme': 'https',
                                    'host': 'gitlab.trgdev.com',
                                    'port': 443,
                                }
                            },
                        }
                    ],
                }
            ],
        }

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
            replace_resp = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
            assert replace_resp.status_code == 200

            response = await client.get('/nested/path')
            assert response.status_code == 200
            assert response.json() == {'ok': True}

        assert observed['url'] == 'https://gitlab.trgdev.com/nested/path'
    finally:
        await app.state.proxy_http_client.aclose()
