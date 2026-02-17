from __future__ import annotations

from pydantic import Field, model_validator

from minow.core.http.schemas.routes.actions import (
    SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID,
    ActionCommand,
    ActionSpec,
    RouteActionEntry,
)
from minow.core.http.schemas.routes.matcher import HttpRequestMatcherSpec
from minow.core.http.schemas.routes.variables import VariableSpec
from minow.core.schemas.base import CoreSchemaBaseModel


class HttpRouteSpec(CoreSchemaBaseModel):
    id: str
    match: HttpRequestMatcherSpec
    variables: list[VariableSpec] = Field(default_factory=list)
    actions: list[RouteActionEntry] = Field(default_factory=list)
    on_no_actions: ActionCommand | str | ActionSpec = SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID

    @model_validator(mode='after')
    def _validate_payload(self) -> 'HttpRouteSpec':
        if not self.id:
            raise ValueError('route id must not be empty')
        if not self.actions and self.on_no_actions == 'skip':
            raise ValueError('route with empty actions cannot have on_no_actions=skip')
        if isinstance(self.on_no_actions, str) and not self.on_no_actions:
            raise ValueError('route.on_no_actions must not be empty')

        seen_ids: set[str] = set()
        for idx, entry in enumerate(self.actions):
            if isinstance(entry, str):
                if not entry:
                    raise ValueError(f'route.actions[{idx}] action id must not be empty')
                continue

            if entry.id is None:
                continue
            if entry.id in seen_ids:
                raise ValueError(f'route action id must be unique within route: {entry.id}')
            seen_ids.add(entry.id)

        names = [item.var for item in self.variables]
        if len(set(names)) != len(names):
            raise ValueError('variables var names must be unique')
        return self
