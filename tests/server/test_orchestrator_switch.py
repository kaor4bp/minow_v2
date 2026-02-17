from __future__ import annotations

from fastapi.testclient import TestClient

from minow.server.app import create_app


def test_server_uses_orchestrator_v2() -> None:
    app = create_app()
    with TestClient(app) as client:
        response = client.get('/minow/admin/health')
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload['orchestrator'] == 'v2'
