from __future__ import annotations

from fastapi.testclient import TestClient

from minow.server.app import create_app


def _minimal_mock_route(route_id: str, path: str) -> dict:
    return {
        'id': route_id,
        'match': {'path': path},
        'actions': [
            {
                'do': 'MOCK',
                'response': {'status_code': 200, 'json': {'route': route_id}},
            }
        ],
    }


def test_rules_replace_merges_routes_and_preserves_system_actions() -> None:
    app = create_app()
    with TestClient(app) as client:
        first = {'schema_version': 3, 'routes': [_minimal_mock_route('r1', '/one')]}
        second = {'schema_version': 3, 'routes': [_minimal_mock_route('r2', '/two')]}

        resp = client.post('/minow/admin/rules/replace', params={'version': 1}, json=first)
        assert resp.status_code == 200, resp.text
        resp = client.post('/minow/admin/rules/replace', params={'version': 2}, json=second)
        assert resp.status_code == 200, resp.text

        loaded = client.get('/minow/admin/rules')
        assert loaded.status_code == 200, loaded.text
        schema = loaded.json()['schema']

        route_ids = {route['id'] for route in schema['routes']}
        assert route_ids == {'r1', 'r2'}
        assert 'system-no-route' in schema['actions_catalog']
        assert 'system-no-actions-response' in schema['actions_catalog']


def test_actions_catalog_delete_keeps_system_actions() -> None:
    app = create_app()
    with TestClient(app) as client:
        seed = {'schema_version': 3, 'routes': [_minimal_mock_route('r1', '/one')]}
        resp = client.post('/minow/admin/rules/replace', params={'version': 1}, json=seed)
        assert resp.status_code == 200, resp.text

        delete_resp = client.delete('/minow/admin/schema/actions_catalog/system-no-route')
        assert delete_resp.status_code == 200, delete_resp.text
        payload = delete_resp.json()
        assert payload['deleted'] is False
        assert payload['protected'] is True

        loaded = client.get('/minow/admin/rules')
        assert loaded.status_code == 200, loaded.text
        assert 'system-no-route' in loaded.json()['schema']['actions_catalog']


def test_schema_crud_assigns_uuid_for_objects_without_id() -> None:
    app = create_app()
    with TestClient(app) as client:
        route_resp = client.post(
            '/minow/admin/schema/routes',
            json={
                'match': {'path': '/generated'},
                'actions': [
                    {
                        'do': 'MOCK',
                        'response': {'status_code': 204},
                    }
                ],
            },
        )
        assert route_resp.status_code == 200, route_resp.text
        route_id = route_resp.json()['id']
        assert isinstance(route_id, str) and route_id

        route_item_resp = client.get(f'/minow/admin/schema/routes/{route_id}')
        assert route_item_resp.status_code == 200, route_item_resp.text
        route_item = route_item_resp.json()['item']
        assert route_item['id'] == route_id
        assert isinstance(route_item['actions'][0]['id'], str) and route_item['actions'][0]['id']

        tap_resp = client.post(
            '/minow/admin/schema/listen_taps',
            json={
                'match': {'path': '/generated'},
            },
        )
        assert tap_resp.status_code == 200, tap_resp.text
        tap_id = tap_resp.json()['id']
        assert isinstance(tap_id, str) and tap_id

        action_resp = client.post(
            '/minow/admin/schema/actions_catalog',
            json={
                'do': 'MOCK',
                'response': {'status_code': 200, 'text': 'ok'},
            },
        )
        assert action_resp.status_code == 200, action_resp.text
        action_id = action_resp.json()['id']
        assert isinstance(action_id, str) and action_id

        action_item = client.get(f'/minow/admin/schema/actions_catalog/{action_id}')
        assert action_item.status_code == 200, action_item.text
        assert action_item.json()['item']['id'] == action_id
