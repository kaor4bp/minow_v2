from __future__ import annotations

import gzip
from pathlib import Path

import httpx
import pytest

from minow.server.app import create_app


@pytest.mark.asyncio
async def test_mvp_proxy_rule_forwards_request_to_upstream() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    observed: dict[str, object] = {}

    def upstream_handler(request: httpx.Request) -> httpx.Response:
        observed['method'] = request.method
        observed['url'] = str(request.url)
        observed['content'] = request.content
        return httpx.Response(
            status_code=201,
            headers={'x-upstream': 'yes', 'connection': 'keep-alive'},
            stream=httpx.ByteStream(b'proxied-ok'),
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'proxy_route',
                'match': {'path': '/api/proxy', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {'scheme': 'https', 'host': 'upstream.example', 'path': '/proxy-target'}
                        },
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200
        response = await client.post('/api/proxy?x=1', content=b'hello-proxy')

    assert response.status_code == 201
    assert response.content == b'proxied-ok'
    assert response.headers.get('x-upstream') == 'yes'
    assert observed['method'] == 'POST'
    assert observed['content'] == b'hello-proxy'
    assert observed['url'] == 'https://upstream.example/proxy-target?x=1'


@pytest.mark.asyncio
async def test_mvp_proxy_decompresses_body_and_strips_content_encoding() -> None:
    app = create_app()
    await app.state.proxy_http_client.aclose()

    observed: dict[str, object] = {}

    def upstream_handler(request: httpx.Request) -> httpx.Response:
        observed['content_encoding'] = request.headers.get('content-encoding')
        observed['raw_body'] = request.content
        return httpx.Response(status_code=200, stream=httpx.ByteStream(b'ok'))

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream_handler))
    app.state.proxy_http_client = mock_client
    app.state.http_orchestrator._proxy_http_client = mock_client

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'proxy_gzip',
                'match': {'path': '/api/proxy-gzip', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'PROXY',
                        'request_modify': {
                            'set_target': {'scheme': 'https', 'host': 'upstream.example', 'path': '/proxy-gzip'}
                        },
                    }
                ],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200

        raw = b'{"k":"v","n":123}'
        compressed = gzip.compress(raw)
        response = await client.post(
            '/api/proxy-gzip',
            content=compressed,
            headers={'content-encoding': 'gzip', 'content-type': 'application/json'},
        )

    assert response.status_code == 200
    assert observed['content_encoding'] is None
    assert observed['raw_body'] == raw


@pytest.mark.asyncio
async def test_mvp_listen_tap_retains_spool_file_path() -> None:
    app = create_app()

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'listen_large_route',
                'match': {'path': '/api/listen', 'method': ['POST']},
                'actions': [
                    {
                        'do': 'MOCK',
                        'response': {'status_code': 204},
                    }
                ],
            }
        ],
        'listen_taps': [
            {
                'id': 'listen_large',
                'match': {'path': '/api/listen', 'method': ['POST']},
                'capture': {'request_body': True, 'response_body': False},
            }
        ],
    }

    payload = b'x' * (3 * 1024 * 1024)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200

        response = await client.post('/api/listen', content=payload)
        listen_response = await client.get('/minow/admin/listen-events', params={'limit': 1})

    assert response.status_code == 204
    assert listen_response.status_code == 200
    payload_json = listen_response.json()
    assert payload_json['count'] >= 1
    last_event = payload_json['events'][-1]
    assert last_event['rule_id'] == 'listen_large'
    assert last_event['spool_file_path'] is not None
    assert last_event['body_size'] == len(payload)

    spool_path = Path(last_event['spool_file_path'])
    assert spool_path.exists()
    assert spool_path.stat().st_size == len(payload)
    spool_path.unlink(missing_ok=True)
