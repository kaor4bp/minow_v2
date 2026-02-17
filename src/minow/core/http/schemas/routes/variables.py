from __future__ import annotations

from typing import Literal

from pydantic import model_validator

from minow.core.schemas import CoreSchemaBaseModel
from minow.core.schemas.types import JsonValue

VariableScalarType = Literal['string', 'int', 'float', 'bool']
VariableCastType = Literal['string', 'int', 'float', 'bool', 'list']


class VariableSpec(CoreSchemaBaseModel):
    var: str
    cast: VariableCastType
    item_cast: VariableScalarType = 'string'
    separator: str = ','
    default: JsonValue | None = None
    on_error: Literal['fail_rule', 'use_default'] = 'fail_rule'

    @model_validator(mode='after')
    def _validate_payload(self) -> 'VariableSpec':
        if not self.var:
            raise ValueError('variables.var must not be empty')
        if self.cast != 'list':
            if self.item_cast != 'string':
                raise ValueError('variables.item_cast is only allowed when cast=list')
            if self.separator != ',':
                raise ValueError('variables.separator is only allowed when cast=list')
        if self.on_error == 'use_default' and self.default is None:
            raise ValueError('variables.default is required when on_error=use_default')
        return self
