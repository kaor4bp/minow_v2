from __future__ import annotations

import base64
import json
import re
from typing import Any

from minow.core.http.orchestrator_v2.models import MockResponsePayload, RouteExecutionContext
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.actions import ActionSpec, MockHttpResponseSpec, RouteActionEntry
from minow.core.http.schemas.routes.document import HttpRouteSpec
from minow.core.http.schemas.routes.operations import HttpRequestMutatorSpec, HttpResponseMutatorSpec

_TEMPLATE_TOKEN_RE = re.compile(r'\{([^{}]+)\}')


def resolve_route_action(*, entry: RouteActionEntry, catalog: dict[str, ActionSpec]) -> ActionSpec | None:
    if isinstance(entry, str):
        return catalog.get(entry)
    return entry


def resolve_event_action(*, action_id: str, context: RouteExecutionContext) -> ActionSpec | None:
    route = context.route
    if action_id in context.catalog:
        return context.catalog[action_id]

    for entry in route.actions:
        if isinstance(entry, str):
            if entry == action_id:
                return context.catalog.get(entry)
            continue
        if entry.id == action_id:
            return entry
    return None


def resolve_request_mutator(
    *, entry: str | HttpRequestMutatorSpec, mutators: dict[str, object]
) -> HttpRequestMutatorSpec:
    if isinstance(entry, HttpRequestMutatorSpec):
        return entry
    resolved = mutators.get(entry)
    if not isinstance(resolved, HttpRequestMutatorSpec):
        raise RuntimeError(f'request mutator not found or invalid: {entry}')
    return resolved


def resolve_response_mutator(
    *, entry: str | HttpResponseMutatorSpec, mutators: dict[str, object]
) -> HttpResponseMutatorSpec:
    if isinstance(entry, HttpResponseMutatorSpec):
        return entry
    resolved = mutators.get(entry)
    if not isinstance(resolved, HttpResponseMutatorSpec):
        raise RuntimeError(f'response mutator not found or invalid: {entry}')
    return resolved


def apply_request_mutator(
    *,
    mutator: HttpRequestMutatorSpec,
    request_headers: list[tuple[str, str]],
    query_params: list[tuple[str, str]],
    target: dict[str, Any],
    bindings: dict[str, Any],
) -> dict[str, Any] | None:
    for key, value in mutator.set_headers.items():
        set_header_pair(request_headers, key, render_template_simple(value, bindings))
    for key in mutator.remove_headers:
        remove_header_pair(request_headers, key)

    for key, value in mutator.set_query.items():
        set_query_param_pair(query_params, key, render_template_simple(value, bindings))
    for key in mutator.remove_query:
        remove_query_param_pair(query_params, key)

    if mutator.set_target is not None:
        if mutator.set_target.scheme is not None:
            target['scheme'] = render_template_simple(mutator.set_target.scheme, bindings)
        if mutator.set_target.host is not None:
            target['host'] = render_template_simple(mutator.set_target.host, bindings)

        explicit_port = 'port' in mutator.set_target.model_fields_set
        if explicit_port and mutator.set_target.port is None:
            target.pop('port', None)
        elif mutator.set_target.port is not None:
            target['port'] = mutator.set_target.port

        if mutator.set_target.path is not None:
            target['path'] = render_template_simple(mutator.set_target.path, bindings)

    if mutator.body:
        return {str(path): resolve_template_value(value, bindings) for path, value in mutator.body.items()}
    return None


def apply_response_mutator(
    *,
    mutator: HttpResponseMutatorSpec,
    headers: dict[str, str],
    status_code: int,
    bindings: dict[str, Any],
) -> tuple[int, dict[str, Any] | None]:
    for key, value in mutator.set_headers.items():
        set_header_dict(headers, key, render_template_simple(value, bindings))
    for key in mutator.remove_headers:
        remove_header_dict(headers, key)

    if mutator.set_status_code is not None:
        status_code = mutator.set_status_code

    if mutator.body:
        body_ops = {str(path): resolve_template_value(value, bindings) for path, value in mutator.body.items()}
        return status_code, body_ops
    return status_code, None


def resolve_mock_response(spec: MockHttpResponseSpec, context: dict[str, Any]) -> MockResponsePayload:
    status_raw = resolve_template_value(spec.status_code, context)
    status_code = int(status_raw)

    headers_value = resolve_template_value(spec.headers, context)
    if not isinstance(headers_value, dict):
        raise RuntimeError('mock response headers must resolve to object')
    headers = {str(key).lower(): str(value) for key, value in headers_value.items()}

    body_kind = _resolve_mock_body(spec=spec, context=context)
    return MockResponsePayload(
        status_code=status_code,
        headers={**headers, **body_kind[1]},
        body=body_kind[0],
    )


def _resolve_mock_body(*, spec: MockHttpResponseSpec, context: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    extra_headers: dict[str, str] = {}

    if spec.body_base64 is not None:
        return base64.b64decode(spec.body_base64), extra_headers

    if spec.text is not None:
        value = resolve_template_value(spec.text, context)
        extra_headers['content-type'] = 'text/plain; charset=utf-8'
        return str(value).encode('utf-8'), extra_headers

    if spec.json_body is not None:
        value = resolve_template_value(spec.json_body, context)
        extra_headers['content-type'] = 'application/json; charset=utf-8'
        return json.dumps(value, ensure_ascii=False).encode('utf-8'), extra_headers

    if spec.body is not None:
        value = resolve_template_value(spec.body, context)
        if isinstance(value, (dict, list)):
            extra_headers['content-type'] = 'application/json; charset=utf-8'
            return json.dumps(value, ensure_ascii=False).encode('utf-8'), extra_headers
        return str(value).encode('utf-8'), extra_headers

    return b'', extra_headers


def resolve_template_value(value: Any, context: dict[str, Any]) -> Any:
    if isinstance(value, str):
        matches = list(_TEMPLATE_TOKEN_RE.finditer(value))
        if not matches:
            return value

        if len(matches) == 1 and matches[0].span() == (0, len(value)):
            return resolve_template_token(matches[0].group(1), context)

        rendered = value
        for match in matches:
            token = match.group(1)
            rendered = rendered.replace(match.group(0), str(resolve_template_token(token, context)))
        return rendered

    if isinstance(value, list):
        return [resolve_template_value(item, context) for item in value]

    if isinstance(value, dict):
        return {str(k): resolve_template_value(v, context) for k, v in value.items()}

    return value


def resolve_template_token(token: str, context: dict[str, Any]) -> Any:
    if token.startswith('dataset[*].'):
        suffix = token[len('dataset[*].') :]
        dataset_value = context.get('dataset')
        if not isinstance(dataset_value, list):
            raise RuntimeError('dataset[*] requires list shaped dataset context')
        return [deep_get(item, suffix) for item in dataset_value]

    if token.startswith('dataset.'):
        suffix = token[len('dataset.') :]
        dataset_value = context.get('dataset')
        if dataset_value is None:
            raise RuntimeError('dataset token used without dataset context')
        return deep_get(dataset_value, suffix)

    if token in context:
        return context[token]

    if '.' in token:
        root, path = token.split('.', 1)
        if root in context:
            return deep_get(context[root], path)

    raise RuntimeError(f'unknown template token: {token}')


def deep_get(value: Any, path: str) -> Any:
    if path == '':
        return value

    current = value
    for part in path.split('.'):
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        raise RuntimeError(f'path not found: {path}')
    return current


def extract_route_bindings(*, route: HttpRouteSpec, request: HttpRequest) -> dict[str, Any]:
    bindings: dict[str, Any] = {}

    for predicate in route.match.headers:
        values = request.headers.get(predicate.key, [])
        if values and predicate.bind:
            bindings[predicate.bind] = values[0]

    for predicate in route.match.query:
        values = request.query_params.get(predicate.key, [])
        if values and predicate.bind:
            bindings[predicate.bind] = values[0]

    return bindings


def apply_variable_casts(*, bindings: dict[str, Any], route: HttpRouteSpec) -> dict[str, Any]:
    normalized = dict(bindings)
    for variable in route.variables:
        if variable.var not in normalized:
            continue
        raw = normalized[variable.var]
        try:
            normalized[variable.var] = cast_variable(
                raw=raw,
                cast=variable.cast,
                separator=variable.separator,
                item_cast=variable.item_cast,
            )
        except Exception:
            if variable.on_error == 'use_default':
                normalized[variable.var] = variable.default
            else:
                raise
    return normalized


def cast_variable(*, raw: Any, cast: str, separator: str, item_cast: str) -> Any:
    if cast == 'string':
        return str(raw)
    if cast == 'int':
        return int(str(raw))
    if cast == 'float':
        return float(str(raw))
    if cast == 'bool':
        lowered = str(raw).strip().lower()
        if lowered in {'true', '1', 'yes'}:
            return True
        if lowered in {'false', '0', 'no'}:
            return False
        raise ValueError(f'cannot cast bool: {raw}')
    if cast == 'list':
        if isinstance(raw, list):
            values = raw
        else:
            values = [item for item in str(raw).split(separator) if item != '']
        return [cast_variable(raw=item, cast=item_cast, separator=separator, item_cast='string') for item in values]
    return raw


def render_template_simple(value: str, bindings: dict[str, Any]) -> str:
    rendered = value
    for match in _TEMPLATE_TOKEN_RE.finditer(value):
        token = match.group(1)
        if token in bindings:
            rendered = rendered.replace(match.group(0), str(bindings[token]))
    return rendered


def render_template_string(*, value: str, request: HttpRequest, bindings: dict[str, Any]) -> str:
    _ = request
    return render_template_simple(value, bindings)


def set_header_pair(headers: list[tuple[str, str]], key: str, value: str) -> None:
    remove_header_pair(headers, key)
    headers.append((key.lower(), value))


def remove_header_pair(headers: list[tuple[str, str]], key: str) -> None:
    lowered = key.lower()
    headers[:] = [item for item in headers if item[0].lower() != lowered]


def set_query_param_pair(query: list[tuple[str, str]], key: str, value: str) -> None:
    remove_query_param_pair(query, key)
    query.append((key, value))


def remove_query_param_pair(query: list[tuple[str, str]], key: str) -> None:
    query[:] = [item for item in query if item[0] != key]


def set_header_dict(headers: dict[str, str], key: str, value: str) -> None:
    headers[key.lower()] = value


def remove_header_dict(headers: dict[str, str], key: str) -> None:
    headers.pop(key.lower(), None)


def jsonable_dict(payload: dict[str, Any] | None) -> dict[str, Any]:
    if not payload:
        return {}
    result: dict[str, Any] = {}
    for key, value in payload.items():
        result[str(key)] = jsonable_value(value)
    return result


def jsonable_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): jsonable_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable_value(item) for item in value]
    return str(value)
