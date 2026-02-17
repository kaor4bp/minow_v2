from __future__ import annotations

from typing import Annotated

from pydantic import (
    Field,
    SerializerFunctionWrapHandler,
    ValidationInfo,
    field_validator,
    model_serializer,
    model_validator,
)

from minow.core.schemas.base import CoreSchemaBaseModel
from minow.core.schemas.types import JsonValue


class SetTargetSpec(CoreSchemaBaseModel):
    scheme: str | None = None
    host: str | None = None
    port: Annotated[int, Field(gt=0, le=65535)] | None = None
    path: str | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'SetTargetSpec':
        for field_name in ('scheme', 'host', 'path'):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f'set_target.{field_name}=null is not supported; omit field to keep current value')
        explicit_port_clear = 'port' in self.model_fields_set and self.port is None
        if (
            self.scheme is None
            and self.host is None
            and self.port is None
            and self.path is None
            and not explicit_port_clear
        ):
            raise ValueError('set_target must define at least one field')
        return self

    @model_serializer(mode='wrap')
    def _serialize(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        payload = handler(self)
        if not isinstance(payload, dict):
            return payload
        # Preserve semantic "remove explicit port" when user passed {"port": null}.
        if 'port' in self.model_fields_set and self.port is None and 'port' not in payload:
            payload['port'] = None
        return payload


class HttpRequestMutatorSpec(CoreSchemaBaseModel):
    set_headers: dict[str, str] = Field(default_factory=dict)
    remove_headers: list[str] = Field(default_factory=list)
    set_query: dict[str, str] = Field(default_factory=dict)
    remove_query: list[str] = Field(default_factory=list)
    set_target: SetTargetSpec | None = None
    body: dict[str, JsonValue] | None = None

    @field_validator('set_headers', 'set_query', mode='before')
    @classmethod
    def _validate_set_maps(
        cls,
        value: object,
        info: ValidationInfo,
    ) -> object:
        if value is None:
            raise ValueError(f'{info.field_name}=null is not supported; omit field instead')
        if not isinstance(value, dict):
            return value
        for key, item in value.items():
            if item is None:
                raise ValueError(f'{info.field_name}.{key}=null is not supported; use remove list or omit field')
        return value

    @field_validator('remove_headers', 'remove_query', mode='before')
    @classmethod
    def _validate_remove_lists(
        cls,
        value: object,
        info: ValidationInfo,
    ) -> object:
        if value is None:
            raise ValueError(f'{info.field_name}=null is not supported; omit field instead')
        if not isinstance(value, list):
            return value
        for idx, item in enumerate(value):
            if item is None:
                raise ValueError(f'{info.field_name}[{idx}]=null is not supported')
        return value

    @model_validator(mode='after')
    def _validate_payload(self) -> 'HttpRequestMutatorSpec':
        if (
            not self.set_headers
            and not self.remove_headers
            and not self.set_query
            and not self.remove_query
            and self.set_target is None
            and self.body is None
        ):
            raise ValueError('request mutator must define at least one operation')
        return self


class HttpResponseMutatorSpec(CoreSchemaBaseModel):
    set_headers: dict[str, str] = Field(default_factory=dict)
    remove_headers: list[str] = Field(default_factory=list)
    set_status_code: Annotated[int, Field(ge=100, le=599)] | None = None
    body: dict[str, JsonValue] | None = None

    @field_validator('set_headers', mode='before')
    @classmethod
    def _validate_set_headers(
        cls,
        value: object,
        info: ValidationInfo,
    ) -> object:
        if value is None:
            raise ValueError(f'{info.field_name}=null is not supported; omit field instead')
        if not isinstance(value, dict):
            return value
        for key, item in value.items():
            if item is None:
                raise ValueError(f'{info.field_name}.{key}=null is not supported; use remove_headers or omit field')
        return value

    @field_validator('remove_headers', mode='before')
    @classmethod
    def _validate_remove_headers(
        cls,
        value: object,
        info: ValidationInfo,
    ) -> object:
        if value is None:
            raise ValueError(f'{info.field_name}=null is not supported; omit field instead')
        if not isinstance(value, list):
            return value
        for idx, item in enumerate(value):
            if item is None:
                raise ValueError(f'{info.field_name}[{idx}]=null is not supported')
        return value

    @model_validator(mode='after')
    def _validate_payload(self) -> 'HttpResponseMutatorSpec':
        if not self.set_headers and not self.remove_headers and self.set_status_code is None and self.body is None:
            raise ValueError('response mutator must define at least one operation')
        return self
