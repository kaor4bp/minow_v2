from __future__ import annotations

from fastapi.testclient import TestClient

from minow.server.app import create_app


def test_event_logs_api_returns_trace_tree() -> None:
    app = create_app()
    with TestClient(app) as client:
        schema = {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'mock_hello',
                    'match': {'path': '= /hello', 'method': ['GET']},
                    'actions': [{'do': 'MOCK', 'response': {'status_code': 200, 'text': 'ok'}}],
                }
            ],
        }
        replace_resp = client.post('/minow/admin/rules/replace', params={'version': 1}, json=schema)
        assert replace_resp.status_code == 200

        request_resp = client.get('/hello')
        assert request_resp.status_code == 200

        logs_resp = client.get('/minow/admin/event-logs', params={'limit': 10})
        assert logs_resp.status_code == 200
        payload = logs_resp.json()
        assert payload['count'] >= 1

        latest_trace = payload['traces'][-1]
        assert latest_trace['kind'] == 'http_request'
        assert isinstance(latest_trace.get('children', []), list)

        stats_resp = client.get('/minow/admin/event-logs/stats')
        assert stats_resp.status_code == 200
        stats_payload = stats_resp.json()
        assert 'stats' in stats_payload
        assert 'queue_max_size' in stats_payload['stats']
