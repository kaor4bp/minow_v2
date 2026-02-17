from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal
from uuid import uuid4

from minow.core.http.orchestrator_v2.system_actions import ensure_system_actions, is_system_action_id
from minow.core.http.schemas.routes.document import HttpSchemaSpec

SchemaSection = Literal['datasets', 'state_machines', 'mutators', 'actions_catalog', 'routes', 'listen_taps']

_MAP_SECTIONS: set[str] = {'datasets', 'state_machines', 'mutators', 'actions_catalog'}
_LIST_SECTIONS: set[str] = {'routes', 'listen_taps'}
_TOP_LEVEL_KEYS: set[str] = {
    'schema_version',
    'settings',
    'datasets',
    'state_machines',
    'mutators',
    'actions_catalog',
    'routes',
    'listen_taps',
}


class SchemaAdminError(ValueError):
    pass


def merge_schema_patch(*, current_schema: HttpSchemaSpec, patch_payload: dict[str, Any]) -> HttpSchemaSpec:
    if not isinstance(patch_payload, dict):
        raise SchemaAdminError('schema patch payload must be an object')

    unknown = sorted(set(patch_payload.keys()) - _TOP_LEVEL_KEYS)
    if unknown:
        raise SchemaAdminError(f'unknown schema patch fields: {unknown}')

    patch = deepcopy(patch_payload)
    _assign_missing_ids_for_patch(patch)

    merged = current_schema.model_dump(mode='python', by_alias=True)
    if 'schema_version' in patch:
        merged['schema_version'] = patch['schema_version']
    if 'settings' in patch:
        merged['settings'] = patch['settings']

    for section in _MAP_SECTIONS:
        if section not in patch:
            continue
        section_patch = patch[section]
        if not isinstance(section_patch, dict):
            raise SchemaAdminError(f'{section} must be an object')
        current_map = dict(merged.get(section, {}))
        for key, value in section_patch.items():
            current_map[str(key)] = value
        merged[section] = current_map

    for section in _LIST_SECTIONS:
        if section not in patch:
            continue
        section_patch = patch[section]
        if not isinstance(section_patch, list):
            raise SchemaAdminError(f'{section} must be a list')
        merged[section] = _merge_list_section(existing=merged.get(section, []), patch=section_patch, section=section)

    validated = HttpSchemaSpec.model_validate(merged)
    return ensure_system_actions(validated)


def get_schema_section_payload(*, schema: HttpSchemaSpec, section: str) -> dict[str, Any]:
    checked = _require_section(section)
    dumped = schema.model_dump(mode='json', by_alias=True, exclude_none=True, exclude_defaults=True)
    if checked in _MAP_SECTIONS:
        items = dumped.get(checked, {})
        if not isinstance(items, dict):
            items = {}
        return {'section': checked, 'count': len(items), 'items': items}
    items = dumped.get(checked, [])
    if not isinstance(items, list):
        items = []
    return {'section': checked, 'count': len(items), 'items': items}


def get_schema_section_item(*, schema: HttpSchemaSpec, section: str, item_id: str) -> dict[str, Any] | None:
    checked = _require_section(section)
    dumped = schema.model_dump(mode='json', by_alias=True, exclude_none=True, exclude_defaults=True)
    if checked in _MAP_SECTIONS:
        items = dumped.get(checked, {})
        if not isinstance(items, dict):
            return None
        item = items.get(item_id)
        if not isinstance(item, dict):
            return None
        return item

    items = dumped.get(checked, [])
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and item.get('id') == item_id:
            return item
    return None


def upsert_schema_section_item(
    *,
    current_schema: HttpSchemaSpec,
    section: str,
    payload: dict[str, Any],
    item_id: str | None = None,
) -> tuple[HttpSchemaSpec, str]:
    checked = _require_section(section)
    if not isinstance(payload, dict):
        raise SchemaAdminError('section payload must be an object')

    section_payload = deepcopy(payload)
    if checked in _MAP_SECTIONS:
        resolved_id = _resolve_payload_id(explicit_id=item_id, payload=section_payload)
        if checked == 'actions_catalog':
            _ensure_action_has_id(action=section_payload, action_id=resolved_id)
        else:
            section_payload.pop('id', None)
        patch: dict[str, Any] = {checked: {resolved_id: section_payload}}
        return merge_schema_patch(current_schema=current_schema, patch_payload=patch), resolved_id

    resolved_id = _resolve_payload_id(explicit_id=item_id, payload=section_payload)
    section_payload['id'] = resolved_id
    if checked == 'routes':
        _assign_missing_ids_for_route(section_payload)
    patch = {checked: [section_payload]}
    return merge_schema_patch(current_schema=current_schema, patch_payload=patch), resolved_id


def delete_schema_section_item(
    *,
    current_schema: HttpSchemaSpec,
    section: str,
    item_id: str,
) -> tuple[HttpSchemaSpec, bool, bool]:
    checked = _require_section(section)
    if not item_id:
        raise SchemaAdminError('item id must not be empty')

    current_payload = current_schema.model_dump(mode='python', by_alias=True)

    if checked in _MAP_SECTIONS:
        items = dict(current_payload.get(checked, {}))
        if checked == 'actions_catalog' and is_system_action_id(item_id):
            return current_schema, False, True
        if item_id not in items:
            return current_schema, False, False
        items.pop(item_id, None)
        current_payload[checked] = items
        validated = HttpSchemaSpec.model_validate(current_payload)
        return ensure_system_actions(validated), True, False

    items = list(current_payload.get(checked, []))
    next_items: list[dict[str, Any]] = []
    removed = False
    for item in items:
        if isinstance(item, dict) and item.get('id') == item_id:
            removed = True
            continue
        next_items.append(item)
    if not removed:
        return current_schema, False, False
    current_payload[checked] = next_items
    validated = HttpSchemaSpec.model_validate(current_payload)
    return ensure_system_actions(validated), True, False


def _require_section(section: str) -> SchemaSection:
    if section not in _MAP_SECTIONS and section not in _LIST_SECTIONS:
        raise SchemaAdminError(f'unknown schema section: {section}')
    return section  # type: ignore[return-value]


def _merge_list_section(*, existing: Any, patch: list[Any], section: str) -> list[dict[str, Any]]:
    if not isinstance(existing, list):
        raise SchemaAdminError(f'{section} current value is not a list')

    merged: list[dict[str, Any]] = [item for item in existing if isinstance(item, dict)]
    index_by_id = {str(item.get('id')): idx for idx, item in enumerate(merged) if isinstance(item.get('id'), str)}

    for raw_item in patch:
        if not isinstance(raw_item, dict):
            raise SchemaAdminError(f'{section} items must be objects')
        item = deepcopy(raw_item)
        item_id = str(item.get('id') or '').strip()
        if not item_id:
            item_id = uuid4().hex
            item['id'] = item_id
        if section == 'routes':
            _assign_missing_ids_for_route(item)
        if item_id in index_by_id:
            merged[index_by_id[item_id]] = item
        else:
            index_by_id[item_id] = len(merged)
            merged.append(item)

    return merged


def _resolve_payload_id(*, explicit_id: str | None, payload: dict[str, Any]) -> str:
    if explicit_id is not None and explicit_id.strip():
        return explicit_id.strip()
    payload_id = payload.get('id')
    if isinstance(payload_id, str) and payload_id.strip():
        return payload_id.strip()
    resolved = uuid4().hex
    payload['id'] = resolved
    return resolved


def _assign_missing_ids_for_patch(patch: dict[str, Any]) -> None:
    actions_catalog = patch.get('actions_catalog')
    if isinstance(actions_catalog, dict):
        normalized_actions_catalog: dict[str, Any] = {}
        for raw_key, raw_action in actions_catalog.items():
            key = str(raw_key).strip() if raw_key is not None else ''
            if not key:
                key = uuid4().hex
            if isinstance(raw_action, dict):
                action = deepcopy(raw_action)
                _ensure_action_has_id(action=action, action_id=key)
                normalized_actions_catalog[key] = action
            else:
                normalized_actions_catalog[key] = raw_action
        patch['actions_catalog'] = normalized_actions_catalog

    routes = patch.get('routes')
    if isinstance(routes, list):
        for route in routes:
            if not isinstance(route, dict):
                continue
            if not route.get('id'):
                route['id'] = uuid4().hex
            _assign_missing_ids_for_route(route)

    taps = patch.get('listen_taps')
    if isinstance(taps, list):
        for tap in taps:
            if isinstance(tap, dict) and not tap.get('id'):
                tap['id'] = uuid4().hex


def _assign_missing_ids_for_route(route: dict[str, Any]) -> None:
    actions = route.get('actions')
    if isinstance(actions, list):
        for entry in actions:
            if isinstance(entry, dict):
                _assign_missing_ids_for_action_tree(entry)
    on_no_actions = route.get('on_no_actions')
    if isinstance(on_no_actions, dict):
        _assign_missing_ids_for_action_tree(on_no_actions)


def _ensure_action_has_id(*, action: dict[str, Any], action_id: str) -> None:
    if not action.get('id'):
        action['id'] = action_id
    _assign_missing_ids_for_action_tree(action)


def _assign_missing_ids_for_action_tree(action: dict[str, Any]) -> None:
    if not action.get('id'):
        action['id'] = uuid4().hex

    if str(action.get('do', '')).upper() != 'PROXY':
        return

    for field in ('on_timeout', 'on_tls_error', 'on_network_error', 'on_disconnect'):
        handler = action.get(field)
        if isinstance(handler, dict):
            _assign_missing_ids_for_action_tree(handler)
