from __future__ import annotations

from pydantic import Field, model_validator

from minow.core.http.schemas.routes.actions import (
    ActionCommand,
    ActionSpec,
    DatasetBindingSpec,
    MockActionSpec,
    ProxyActionSpec,
    RedirectActionSpec,
)
from minow.core.http.schemas.routes.operations import HttpRequestMutatorSpec, HttpResponseMutatorSpec
from minow.core.http.schemas.routes.route import HttpRouteSpec
from minow.core.http.schemas.routes.settings import SettingsSpec
from minow.core.http.schemas.routes.tap import HttpListenTapSpec
from minow.core.schemas.base import CoreSchemaBaseModel
from minow.core.schemas.catalog import DatasetSpec
from minow.core.schemas.state import StateMachineSpec


class HttpSchemaSpec(CoreSchemaBaseModel):
    schema_version: int = 3
    settings: SettingsSpec | None = None
    datasets: dict[str, DatasetSpec] = Field(default_factory=dict)
    state_machines: dict[str, StateMachineSpec] = Field(default_factory=dict)
    mutators: dict[str, HttpRequestMutatorSpec | HttpResponseMutatorSpec] = Field(default_factory=dict)
    actions_catalog: dict[str, ActionSpec] = Field(default_factory=dict)
    routes: list[HttpRouteSpec] = Field(default_factory=list)
    listen_taps: list[HttpListenTapSpec] = Field(default_factory=list)

    @model_validator(mode='after')
    def _validate_payload(self) -> 'HttpSchemaSpec':
        if self.schema_version < 1:
            raise ValueError('schema_version must be >= 1')

        route_ids = [route.id for route in self.routes]
        if len(set(route_ids)) != len(route_ids):
            raise ValueError('route ids must be unique')
        tap_ids = [tap.id for tap in self.listen_taps]
        if len(set(tap_ids)) != len(tap_ids):
            raise ValueError('listen tap ids must be unique')

        for key in self.actions_catalog.keys():
            if not key:
                raise ValueError('actions_catalog id must not be empty')

        catalog_action_ids = set(self.actions_catalog.keys())
        catalog_inline_ids: set[str] = set()
        for catalog_id, action in self.actions_catalog.items():
            if action.id is not None:
                if action.id in catalog_inline_ids:
                    raise ValueError(f'actions_catalog action.id must be unique: {action.id}')
                catalog_inline_ids.add(action.id)
        catalog_all_ids = set(catalog_action_ids) | set(catalog_inline_ids)

        for catalog_id, action in self.actions_catalog.items():
            self._validate_action_tree(
                action=action,
                allowed_on_event_ids=catalog_all_ids,
                datasets=self.datasets,
                context=f'actions_catalog.{catalog_id}',
            )

        for route in self.routes:
            route_action_ids = set(catalog_all_ids)
            for entry in route.actions:
                if isinstance(entry, str):
                    route_action_ids.add(entry)
                elif entry.id is not None:
                    route_action_ids.add(entry.id)
            if isinstance(route.on_no_actions, str):
                route_action_ids.add(route.on_no_actions)
            elif (
                isinstance(route.on_no_actions, (MockActionSpec, RedirectActionSpec, ProxyActionSpec))
                and route.on_no_actions.id
            ):
                route_action_ids.add(route.on_no_actions.id)

            for idx, entry in enumerate(route.actions):
                if isinstance(entry, str):
                    if entry not in catalog_action_ids:
                        raise ValueError(f'route {route.id} action ref not found in actions_catalog: {entry}')
                else:
                    self._validate_action_tree(
                        action=entry,
                        allowed_on_event_ids=route_action_ids,
                        datasets=self.datasets,
                        context=f'route {route.id} actions[{idx}]',
                    )
            self._validate_handler_ref(
                handler=route.on_no_actions,
                allowed_on_event_ids=route_action_ids,
                context=f'route {route.id}.on_no_actions',
            )
            if isinstance(route.on_no_actions, (MockActionSpec, RedirectActionSpec, ProxyActionSpec)):
                self._validate_action_tree(
                    action=route.on_no_actions,
                    allowed_on_event_ids=route_action_ids,
                    datasets=self.datasets,
                    context=f'route {route.id}.on_no_actions',
                )

        return self

    def _validate_action_tree(
        self,
        *,
        action: ActionSpec,
        allowed_on_event_ids: set[str],
        datasets: dict[str, DatasetSpec],
        context: str,
    ) -> None:
        for nested_action, nested_context in _iter_nested_actions(action=action, context=context):
            if nested_action.do == 'MOCK' and nested_action.dataset is not None:
                self._validate_dataset_binding(
                    binding=nested_action.dataset,
                    datasets=datasets,
                    context=f'{nested_context}.dataset',
                )

            if nested_action.do == 'PROXY':
                for event_name, handler in (
                    ('on_timeout', nested_action.on_timeout),
                    ('on_tls_error', nested_action.on_tls_error),
                    ('on_network_error', nested_action.on_network_error),
                    ('on_disconnect', nested_action.on_disconnect),
                ):
                    self._validate_handler_ref(
                        handler=handler,
                        allowed_on_event_ids=allowed_on_event_ids,
                        context=f'{nested_context}.{event_name}',
                    )

    @staticmethod
    def _validate_dataset_binding(
        *, binding: DatasetBindingSpec, datasets: dict[str, DatasetSpec], context: str
    ) -> None:
        if isinstance(binding.source, str) and binding.source not in datasets:
            raise ValueError(f'{context}.source references unknown dataset id: {binding.source}')

    @staticmethod
    def _validate_handler_ref(
        *,
        handler: ActionCommand | str | ActionSpec | None,
        allowed_on_event_ids: set[str],
        context: str,
    ) -> None:
        if handler is None:
            return
        if isinstance(handler, str):
            if handler in {'skip', 'drop_request'}:
                return
            if handler.startswith('system-'):
                return
            if handler not in allowed_on_event_ids:
                raise ValueError(f'{context} references unknown action id: {handler}')
            return


def _iter_nested_actions(*, action: ActionSpec, context: str) -> list[tuple[ActionSpec, str]]:
    result: list[tuple[ActionSpec, str]] = [(action, context)]
    if action.do != 'PROXY':
        return result

    for event_name, handler in (
        ('on_timeout', action.on_timeout),
        ('on_tls_error', action.on_tls_error),
        ('on_network_error', action.on_network_error),
        ('on_disconnect', action.on_disconnect),
    ):
        if handler is None or isinstance(handler, str):
            continue
        result.extend(_iter_nested_actions(action=handler, context=f'{context}.{event_name}'))
    return result
