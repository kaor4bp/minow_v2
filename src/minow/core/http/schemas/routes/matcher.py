from __future__ import annotations

from typing import Annotated

from pydantic import ConfigDict, Field, ValidationInfo, field_validator, model_validator

from minow.core.http.schemas.routes.types import HttpMethod
from minow.core.schemas.base import CoreSchemaBaseModel
from minow.core.schemas.predicates import BodyMatcherSpec
from minow.core.schemas.types import JsonValue


class KeyValueMatcherSpec(CoreSchemaBaseModel):
    model_config = ConfigDict(extra='forbid', populate_by_name=True)

    key: str
    bind: str | None = None
    exact: str | list[str] | None = None

    eq: JsonValue | None = None
    ne: JsonValue | None = None
    gt: JsonValue | None = None
    gte: JsonValue | None = None
    lt: JsonValue | None = None
    lte: JsonValue | None = None
    in_: list[JsonValue] | None = Field(default=None, alias='in')
    not_in: list[JsonValue] | None = None
    contains: str | None = None
    regex: str | None = None
    exists: bool | None = None
    not_exists: bool | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'KeyValueMatcherSpec':
        if not self.key:
            raise ValueError('key must not be empty')

        payload = [
            self.exact,
            self.eq,
            self.ne,
            self.gt,
            self.gte,
            self.lt,
            self.lte,
            self.in_,
            self.not_in,
            self.contains,
            self.regex,
        ]
        has_comparison = any(item is not None for item in payload)
        has_exists = self.exists is True
        has_not_exists = self.not_exists is True

        if not has_comparison and not has_exists and not has_not_exists:
            raise ValueError('matcher must define at least one operator')
        if has_exists and has_not_exists:
            raise ValueError('exists and not_exists cannot both be true')
        if (has_exists or has_not_exists) and has_comparison:
            raise ValueError('exists/not_exists cannot be combined with comparison operators')
        return self


class StatusCodeMatcherSpec(CoreSchemaBaseModel):
    model_config = ConfigDict(extra='forbid', populate_by_name=True)

    eq: Annotated[int, Field(ge=100, le=599)] | None = None
    ne: Annotated[int, Field(ge=100, le=599)] | None = None
    gt: Annotated[int, Field(ge=100, le=599)] | None = None
    gte: Annotated[int, Field(ge=100, le=599)] | None = None
    lt: Annotated[int, Field(ge=100, le=599)] | None = None
    lte: Annotated[int, Field(ge=100, le=599)] | None = None
    in_: list[Annotated[int, Field(ge=100, le=599)]] | None = Field(default=None, alias='in')
    not_in: list[Annotated[int, Field(ge=100, le=599)]] | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'StatusCodeMatcherSpec':
        if not any(
            item is not None for item in [self.eq, self.ne, self.gt, self.gte, self.lt, self.lte, self.in_, self.not_in]
        ):
            raise ValueError('status_code must define at least one operator')
        return self


class HttpRequestMatcherSpec(CoreSchemaBaseModel):
    method: HttpMethod | list[HttpMethod] | None = None
    path: str
    headers: list[KeyValueMatcherSpec] = Field(default_factory=list)
    query: list[KeyValueMatcherSpec] = Field(default_factory=list)
    body: BodyMatcherSpec | None = None

    @model_validator(mode='after')
    def _validate_method(self) -> 'HttpRequestMatcherSpec':
        if isinstance(self.method, list) and not self.method:
            raise ValueError('method list must not be empty')
        if not self.path:
            raise ValueError('path must not be empty')
        return self

    @field_validator('headers', 'query', mode='before')
    @classmethod
    def _normalize_kv_matchers(
        cls,
        value: object,
        info: ValidationInfo,
    ) -> object:
        if value is None:
            return []
        if isinstance(value, dict):
            out: list[dict[str, object]] = []
            for key, raw in value.items():
                if isinstance(raw, str):
                    out.append({'key': key, 'exact': raw})
                    continue
                if isinstance(raw, list):
                    if not all(isinstance(item, str) for item in raw):
                        raise ValueError(f'{info.field_name}.{key} list must contain only strings')
                    out.append({'key': key, 'exact': raw})
                    continue
                raise ValueError(f'{info.field_name}.{key} must be string or list[string]')
            return out
        return value


class HttpResponseMatcherSpec(CoreSchemaBaseModel):
    status_code: StatusCodeMatcherSpec | None = None
    headers: list[KeyValueMatcherSpec] = Field(default_factory=list)
    body: BodyMatcherSpec | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'HttpResponseMatcherSpec':
        if self.status_code is None and not self.headers and self.body is None:
            raise ValueError('response matcher must define at least one condition')
        return self

    @field_validator('headers', mode='before')
    @classmethod
    def _normalize_headers(
        cls,
        value: object,
    ) -> object:
        if value is None:
            return []
        if isinstance(value, dict):
            out: list[dict[str, object]] = []
            for key, raw in value.items():
                if isinstance(raw, str):
                    out.append({'key': key, 'exact': raw})
                    continue
                if isinstance(raw, list):
                    if not all(isinstance(item, str) for item in raw):
                        raise ValueError(f'headers.{key} list must contain only strings')
                    out.append({'key': key, 'exact': raw})
                    continue
                raise ValueError(f'headers.{key} must be string or list[string]')
            return out
        return value
