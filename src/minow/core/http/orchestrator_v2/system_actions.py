from __future__ import annotations

from minow.core.http.schemas.routes.actions import (
    SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID,
    SYSTEM_ACTION_TIMEOUT_ERROR_ID,
    SYSTEM_ACTION_TLS_ERROR_ID,
    ActionSpec,
    MockActionSpec,
    MockHttpResponseSpec,
    ProxyActionSpec,
    RedirectActionSpec,
    RouteActionEntry,
)
from minow.core.http.schemas.routes.document import HttpRouteSpec, HttpSchemaSpec

SYSTEM_ACTION_ALL_ROUTES_FAILED_ID = 'system-all-routes-failed'
SYSTEM_ACTION_NO_ROUTE_ID = 'system-no-route'
SYSTEM_COMMAND_SKIP = 'skip'
SYSTEM_COMMAND_DROP_REQUEST = 'drop_request'

_SYSTEM_ACTION_IDS: tuple[str, ...] = (
    SYSTEM_ACTION_TIMEOUT_ERROR_ID,
    SYSTEM_ACTION_TLS_ERROR_ID,
    SYSTEM_ACTION_ALL_ROUTES_FAILED_ID,
    SYSTEM_ACTION_NO_ROUTE_ID,
    SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID,
)

SYSTEM_ACTION_IDS: tuple[str, ...] = _SYSTEM_ACTION_IDS


def is_system_action_id(action_id: str) -> bool:
    return action_id in _SYSTEM_ACTION_IDS


def ensure_system_actions(schema: HttpSchemaSpec) -> HttpSchemaSpec:
    normalized_catalog = {key: _normalize_action(action) for key, action in schema.actions_catalog.items()}
    defaults = _default_system_actions()
    for action_id in _SYSTEM_ACTION_IDS:
        current = normalized_catalog.get(action_id)
        if isinstance(current, MockActionSpec):
            normalized_catalog[action_id] = current.model_copy(update={'id': action_id}, deep=True)
            continue
        normalized_catalog[action_id] = defaults[action_id]

    normalized_routes = [_normalize_route(route) for route in schema.routes]

    return schema.model_copy(
        update={
            'actions_catalog': normalized_catalog,
            'routes': normalized_routes,
        },
        deep=True,
    )


def _normalize_route(route: HttpRouteSpec) -> HttpRouteSpec:
    actions: list[RouteActionEntry] = []
    for entry in route.actions:
        if isinstance(entry, str):
            actions.append(entry)
            continue
        actions.append(_normalize_action(entry))
    on_no_actions = route.on_no_actions
    if isinstance(on_no_actions, (MockActionSpec, RedirectActionSpec, ProxyActionSpec)):
        on_no_actions = _normalize_action(on_no_actions)
    return route.model_copy(
        update={
            'actions': actions,
            'on_no_actions': on_no_actions,
        },
        deep=True,
    )


def _normalize_action(action: ActionSpec) -> ActionSpec:
    if isinstance(action, RedirectActionSpec):
        return action
    if isinstance(action, MockActionSpec):
        return action
    if isinstance(action, ProxyActionSpec):
        return action.model_copy(
            update={
                'on_timeout': _normalize_handler(action.on_timeout, default=SYSTEM_ACTION_TIMEOUT_ERROR_ID),
                'on_tls_error': _normalize_handler(action.on_tls_error, default=SYSTEM_ACTION_TLS_ERROR_ID),
                'on_network_error': _normalize_handler(action.on_network_error, default=SYSTEM_COMMAND_SKIP),
                'on_disconnect': _normalize_handler(action.on_disconnect, default=SYSTEM_COMMAND_DROP_REQUEST),
            },
            deep=True,
        )
    return action


def _normalize_handler(handler: object | None, *, default: str) -> object:
    if handler is None:
        return default
    if isinstance(handler, (MockActionSpec, RedirectActionSpec, ProxyActionSpec)):
        return _normalize_action(handler)
    return handler


def _default_system_actions() -> dict[str, ActionSpec]:
    return {
        SYSTEM_ACTION_TIMEOUT_ERROR_ID: MockActionSpec(
            id=SYSTEM_ACTION_TIMEOUT_ERROR_ID,
            do='MOCK',
            response=MockHttpResponseSpec(status_code=504, json={'error': 'timeout'}),
        ),
        SYSTEM_ACTION_TLS_ERROR_ID: MockActionSpec(
            id=SYSTEM_ACTION_TLS_ERROR_ID,
            do='MOCK',
            response=MockHttpResponseSpec(status_code=525, json={'error': 'tls'}),
        ),
        SYSTEM_ACTION_ALL_ROUTES_FAILED_ID: MockActionSpec(
            id=SYSTEM_ACTION_ALL_ROUTES_FAILED_ID,
            do='MOCK',
            response=MockHttpResponseSpec(
                status_code=502,
                json={
                    'error': 'all executable matched routes failed',
                    'matched_route_ids': '{meta.matched_route_ids}',
                    'execution_failures': '{meta.execution_failures}',
                },
            ),
        ),
        SYSTEM_ACTION_NO_ROUTE_ID: MockActionSpec(
            id=SYSTEM_ACTION_NO_ROUTE_ID,
            do='MOCK',
            response=MockHttpResponseSpec(
                status_code=404,
                json={
                    'error': 'no executable matched route',
                    'matched_route_ids': '{meta.matched_route_ids}',
                    'routed_route_ids': '{meta.routed_route_ids}',
                    'unsupported_route_ids': '{meta.unsupported_route_ids}',
                    'compile_issues': '{meta.compile_issues}',
                },
            ),
        ),
        SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID: MockActionSpec(
            id=SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID,
            do='MOCK',
            response=MockHttpResponseSpec(
                status_code=500,
                json={
                    'error': 'route matched but no action produced response',
                    'route_id': '{meta.route_id}',
                    'skip_reasons': '{meta.skip_reasons}',
                },
            ),
        ),
    }
