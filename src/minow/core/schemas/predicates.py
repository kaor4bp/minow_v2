from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import Field, model_validator

from minow.core.schemas.base import CoreSchemaBaseModel
from minow.core.schemas.types import JsonValue, LogicalMode


class JsonBodyPredicateSpec(CoreSchemaBaseModel):
    kind: Literal['json'] = 'json'
    path_engine: Literal['JSONPointer'] = 'JSONPointer'
    path: str | None = None
    rule_engine: Literal['JsonLogic'] = 'JsonLogic'
    rule: JsonValue

    @model_validator(mode='after')
    def _validate_payload(self) -> 'JsonBodyPredicateSpec':
        if self.path is not None and self.path != '' and not self.path.startswith('/'):
            raise ValueError('json body predicate path must be JSONPointer and start with "/"')
        return self


class BodyPredicateGroupSpec(CoreSchemaBaseModel):
    mode: LogicalMode = 'all'
    predicates: list['BodyPredicateNode'] = Field(default_factory=list)

    @model_validator(mode='after')
    def _validate_group(self) -> 'BodyPredicateGroupSpec':
        if not self.predicates:
            raise ValueError('group predicates must not be empty')
        return self


BodyPredicateNode: TypeAlias = JsonBodyPredicateSpec | BodyPredicateGroupSpec


class BodyMatcherSpec(CoreSchemaBaseModel):
    mode: LogicalMode = 'all'
    allow_materialization: bool
    predicates: list[BodyPredicateNode] = Field(default_factory=list)

    @model_validator(mode='after')
    def _validate_group(self) -> 'BodyMatcherSpec':
        if not self.predicates:
            raise ValueError('body.predicates must not be empty')
        return self


BodyPredicateGroupSpec.model_rebuild()
BodyMatcherSpec.model_rebuild()
