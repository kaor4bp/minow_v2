from __future__ import annotations

from minow.core.http.orchestrator_v2.system_actions import (
    SYSTEM_ACTION_ALL_ROUTES_FAILED_ID,
    SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID,
    SYSTEM_ACTION_NO_ROUTE_ID,
    SYSTEM_ACTION_TIMEOUT_ERROR_ID,
    SYSTEM_ACTION_TLS_ERROR_ID,
    SYSTEM_COMMAND_DROP_REQUEST,
    SYSTEM_COMMAND_SKIP,
    ensure_system_actions,
)
from minow.core.http.schemas.routes.actions import MockActionSpec, ProxyActionSpec
from minow.core.http.schemas.routes.document import HttpSchemaSpec


def test_system_actions_v2_injects_defaults_and_proxy_handlers() -> None:
    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'proxy_route',
                    'match': {'path': '/search'},
                    'actions': [{'do': 'PROXY'}],
                }
            ],
        }
    )

    migrated = ensure_system_actions(schema)
    action = migrated.routes[0].actions[0]
    assert isinstance(action, ProxyActionSpec)
    assert action.on_timeout == SYSTEM_ACTION_TIMEOUT_ERROR_ID
    assert action.on_tls_error == SYSTEM_ACTION_TLS_ERROR_ID
    assert action.on_network_error == SYSTEM_COMMAND_SKIP
    assert action.on_disconnect == SYSTEM_COMMAND_DROP_REQUEST

    assert SYSTEM_ACTION_TIMEOUT_ERROR_ID in migrated.actions_catalog
    assert SYSTEM_ACTION_TLS_ERROR_ID in migrated.actions_catalog
    assert SYSTEM_ACTION_ALL_ROUTES_FAILED_ID in migrated.actions_catalog
    assert SYSTEM_ACTION_NO_ROUTE_ID in migrated.actions_catalog
    assert SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID in migrated.actions_catalog
    assert migrated.routes[0].on_no_actions == SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID


def test_system_actions_v2_forces_reserved_actions_to_mock() -> None:
    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'actions_catalog': {
                SYSTEM_ACTION_NO_ROUTE_ID: {
                    'do': 'PROXY',
                    'request_modify': {'set_target': {'scheme': 'https', 'host': 'example.com'}},
                }
            },
            'routes': [],
        }
    )

    migrated = ensure_system_actions(schema)
    reserved = migrated.actions_catalog[SYSTEM_ACTION_NO_ROUTE_ID]
    assert isinstance(reserved, MockActionSpec)
    assert reserved.id == SYSTEM_ACTION_NO_ROUTE_ID
