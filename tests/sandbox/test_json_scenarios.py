from __future__ import annotations

import gzip
import json
from pathlib import Path

import httpx
import pytest

from minow.server.app import create_app


def _cleanup_spool_files(events: list[dict[str, object]]) -> None:
    for event in events:
        path = event.get('spool_file_path')
        if not isinstance(path, str) or not path:
            continue
        Path(path).unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_sandbox_listen_and_mock_with_gzip_request() -> None:
    app = create_app()

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'listen_mock_route',
                'match': {'path': '/sandbox/listen', 'method': ['POST']},
                'actions': [{'do': 'MOCK', 'response': {'status_code': 200, 'json': {'ok': True}}}],
            }
        ],
        'listen_taps': [
            {
                'id': 'listen_tap',
                'match': {'path': '/sandbox/listen', 'method': ['POST']},
                'capture': {'request_body': True, 'response_body': False},
            }
        ],
    }

    raw = json.dumps({'kind': 'listen'}, separators=(',', ':')).encode('utf-8')
    compressed = gzip.compress(raw)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200

        response = await client.post(
            '/sandbox/listen',
            content=compressed,
            headers={'content-encoding': 'gzip', 'content-type': 'application/json'},
        )
        assert response.status_code == 200
        assert response.json() == {'ok': True}

        listen_response = await client.get('/minow/admin/listen-events', params={'limit': 10})
        assert listen_response.status_code == 200
        payload = listen_response.json()
        events = payload.get('events', [])
        assert isinstance(events, list)
        assert events, 'expected at least one listen event'

        last = events[-1]
        assert last['rule_id'] == 'listen_tap'
        assert last['method'] == 'POST'
        assert last['path'] == '/sandbox/listen'
        assert last['body_size'] == len(raw)
        assert last['spool_file_path'] is not None

    _cleanup_spool_files(events)


@pytest.mark.asyncio
async def test_sandbox_mock_json_predicates_with_fallback() -> None:
    app = create_app()

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'user_42',
                'match': {
                    'path': '/sandbox/users',
                    'method': ['POST'],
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
                'actions': [{'do': 'MOCK', 'response': {'status_code': 200, 'json': {'user': 42}}}],
            },
            {
                'id': 'fallback',
                'match': {'path': '/sandbox/users', 'method': ['POST']},
                'actions': [{'do': 'MOCK', 'response': {'status_code': 200, 'json': {'fallback': True}}}],
            },
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200

        r1 = await client.post('/sandbox/users', content=json.dumps({'user': {'id': 42}}).encode('utf-8'))
        assert r1.status_code == 200
        assert r1.json() == {'user': 42}

        r2 = await client.post('/sandbox/users', content=json.dumps({'user': {'id': 7}}).encode('utf-8'))
        assert r2.status_code == 200
        assert r2.json() == {'fallback': True}


@pytest.mark.asyncio
async def test_sandbox_exact_redirect_rule() -> None:
    app = create_app()

    schema = {
        'schema_version': 3,
        'routes': [
            {
                'id': 'redirect_exact',
                'match': {'path': '= /sandbox/legacy', 'method': ['GET']},
                'actions': [{'do': 'REDIRECT', 'status_code': 308, 'url': 'https://example.org/new'}],
            }
        ],
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:
        replace = await client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace.status_code == 200

        response = await client.get('/sandbox/legacy', follow_redirects=False)

    assert response.status_code == 308
    assert response.headers.get('location') == 'https://example.org/new'
