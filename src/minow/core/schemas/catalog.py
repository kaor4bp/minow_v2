from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from minow.core.schemas.base import CoreSchemaBaseModel


class DatasetSpec(CoreSchemaBaseModel):
    key_field: str
    value_kind: Literal['object', 'http_response', 'scalar', 'binary']
    ttl_seconds: int | None = Field(default=None, gt=0)

    @model_validator(mode='after')
    def _validate_payload(self) -> 'DatasetSpec':
        if not self.key_field:
            raise ValueError('dataset key_field must not be empty')
        return self
