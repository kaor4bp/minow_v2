from __future__ import annotations

from typing import Any

from minow.core.datasets import DatasetNotFoundError, DatasetStorage
from minow.core.http.orchestrator_v2.helpers_common import render_template_string
from minow.core.http.orchestrator_v2.models import ActionFailSignal, ActionSkipSignal
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.actions import DatasetBindingSpec
from minow.core.http.schemas.routes.document import HttpRouteSpec


def composite_dataset_key(key_map: dict[str, str]) -> str:
    parts = [f'{key}={key_map[key]}' for key in sorted(key_map.keys())]
    return '|'.join(parts)


def dataset_lookup_one(
    *, dataset: dict[str, object], key_map: dict[str, str], allow_many_per_key: bool
) -> object | list[object] | None:
    candidates: list[str] = []
    if len(key_map) == 1:
        candidates.extend(key_map.values())
    candidates.append(composite_dataset_key(key_map))

    payload: object | None = None
    for key in candidates:
        if key in dataset:
            payload = dataset[key]
            break

    if payload is None:
        return None

    if allow_many_per_key:
        if isinstance(payload, list):
            return list(payload)
        return [payload]

    if isinstance(payload, list):
        if len(payload) == 1:
            return payload[0]
        raise RuntimeError('dataset key resolved to multiple objects but allow_many_per_key=false')
    return payload


def on_not_exists_signal(policy: str) -> object:
    if policy == 'skip_step':
        return ActionSkipSignal
    return ActionFailSignal


def is_not_found(*, found_count: int, missing_count: int, total: int, not_found_scope: str) -> bool:
    if total <= 0:
        return True
    if not_found_scope == 'any':
        return missing_count > 0
    return found_count == 0


async def lookup_dataset_binding(
    *,
    dataset_storage: DatasetStorage | None,
    binding: DatasetBindingSpec,
    request: HttpRequest,
    route: HttpRouteSpec,
    bindings: dict[str, Any],
) -> Any:
    _ = route
    source_dataset: dict[str, object] | None = None

    if isinstance(binding.source, str):
        if dataset_storage is None:
            return on_not_exists_signal(binding.lookup.on_not_exists)
        try:
            source_dataset = await dataset_storage.get_dataset(binding.source)
        except DatasetNotFoundError:
            source_dataset = None
    else:
        source_dataset = None

    if source_dataset is None:
        source_dataset = {}

    lookup = binding.lookup
    if lookup.mode == 'one':
        assert lookup.key is not None
        key_map = {
            k: render_template_string(value=v, request=request, bindings=bindings) for k, v in lookup.key.items()
        }
        found = dataset_lookup_one(
            dataset=source_dataset, key_map=key_map, allow_many_per_key=lookup.allow_many_per_key
        )
        if found is None:
            return on_not_exists_signal(lookup.on_not_exists)
        return found

    assert lookup.keys is not None
    grouped_results: list[list[object]] = []
    found_count = 0
    missing_count = 0

    for key_item in lookup.keys:
        key_map = {k: render_template_string(value=v, request=request, bindings=bindings) for k, v in key_item.items()}
        found = dataset_lookup_one(
            dataset=source_dataset, key_map=key_map, allow_many_per_key=lookup.allow_many_per_key
        )
        if found is None:
            missing_count += 1
            grouped_results.append([])
            continue

        found_count += 1
        if isinstance(found, list):
            grouped_results.append(list(found))
        else:
            grouped_results.append([found])

    if is_not_found(
        found_count=found_count,
        missing_count=missing_count,
        total=len(lookup.keys),
        not_found_scope=lookup.not_found_scope,
    ):
        return on_not_exists_signal(lookup.on_not_exists)

    if binding.result_shape == 'grouped':
        return grouped_results

    flat: list[object] = []
    for group in grouped_results:
        flat.extend(group)
    return flat
