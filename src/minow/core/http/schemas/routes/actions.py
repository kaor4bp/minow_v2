from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

from pydantic import Field, model_validator

from minow.core.http.schemas.routes.matcher import HttpResponseMatcherSpec
from minow.core.http.schemas.routes.operations import HttpRequestMutatorSpec, HttpResponseMutatorSpec
from minow.core.schemas.base import CoreSchemaBaseModel
from minow.core.schemas.catalog import DatasetSpec
from minow.core.schemas.state import StateSelectorSpec
from minow.core.schemas.types import DatasetResultShape, JsonValue, NotFoundScope

SYSTEM_ACTION_TIMEOUT_ERROR_ID = 'system-timeout-error'
SYSTEM_ACTION_TLS_ERROR_ID = 'system-tls-error'
SYSTEM_ACTION_NO_ACTIONS_RESPONSE_ID = 'system-no-actions-response'

ActionCommand: TypeAlias = Literal['skip', 'drop_request']


class MockHttpResponseSpec(CoreSchemaBaseModel):
    status_code: int | str = 200
    headers: dict[str, str] | str = Field(default_factory=dict)
    body: JsonValue | str | None = None
    json_body: JsonValue | str | None = Field(default=None, alias='json')
    text: str | None = None
    body_base64: str | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'MockHttpResponseSpec':
        if isinstance(self.status_code, int) and not (100 <= self.status_code <= 599):
            raise ValueError('status_code int must be in range [100..599]')
        body_kinds = [
            self.body is not None,
            self.json_body is not None,
            self.text is not None,
            self.body_base64 is not None,
        ]
        if sum(1 for item in body_kinds if item) > 1:
            raise ValueError('response body must define only one of body/json/text/body_base64')
        return self


class DatasetLookupSpec(CoreSchemaBaseModel):
    mode: Literal['one', 'many'] = 'one'
    key: dict[str, str] | None = None
    keys: list[dict[str, str]] | None = None
    on_not_exists: Literal['skip_step', 'fail_step'] = 'skip_step'
    not_found_scope: NotFoundScope = 'all'
    allow_many_per_key: bool = False

    @model_validator(mode='after')
    def _validate_payload(self) -> 'DatasetLookupSpec':
        if self.mode == 'one':
            if self.key is None or not self.key:
                raise ValueError('dataset.lookup.key must be defined for mode=one')
            if self.keys is not None:
                raise ValueError('dataset.lookup.keys is not allowed for mode=one')
        if self.mode == 'many':
            if self.keys is None or not self.keys:
                raise ValueError('dataset.lookup.keys must be defined for mode=many')
            if self.key is not None:
                raise ValueError('dataset.lookup.key is not allowed for mode=many')
            for idx, item in enumerate(self.keys):
                if not item:
                    raise ValueError(f'dataset.lookup.keys[{idx}] must not be empty')
        return self


class DatasetBindingSpec(CoreSchemaBaseModel):
    source: str | DatasetSpec
    lookup: DatasetLookupSpec
    result_shape: DatasetResultShape = 'flat'

    @model_validator(mode='after')
    def _validate_payload(self) -> 'DatasetBindingSpec':
        if isinstance(self.source, str) and not self.source:
            raise ValueError('dataset.source id must not be empty')
        return self


class RedirectActionSpec(CoreSchemaBaseModel):
    id: str | None = None
    do: Literal['REDIRECT']
    status_code: Annotated[int, Field(ge=300, le=399)] = 307
    url: str

    @model_validator(mode='after')
    def _validate_payload(self) -> 'RedirectActionSpec':
        if self.id is not None and not self.id:
            raise ValueError('redirect action id must not be empty')
        if not self.url:
            raise ValueError('redirect url must not be empty')
        return self


class MockActionSpec(CoreSchemaBaseModel):
    id: str | None = None
    do: Literal['MOCK']
    dataset: DatasetBindingSpec | None = None
    response: MockHttpResponseSpec
    response_modify: str | HttpResponseMutatorSpec | None = None
    state: StateSelectorSpec | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'MockActionSpec':
        if self.id is not None and not self.id:
            raise ValueError('mock action id must not be empty')
        if isinstance(self.response_modify, str) and not self.response_modify:
            raise ValueError('response mutator id must not be empty')
        return self


class ProxyActionSpec(CoreSchemaBaseModel):
    id: str | None = None
    do: Literal['PROXY']
    patch_cors: bool = False
    request_modify: str | HttpRequestMutatorSpec | None = None
    response_match: HttpResponseMatcherSpec | None = None
    response_modify: str | HttpResponseMutatorSpec | None = None
    state: StateSelectorSpec | None = None
    on_timeout: 'ActionHandlerSpec' = SYSTEM_ACTION_TIMEOUT_ERROR_ID
    on_tls_error: 'ActionHandlerSpec' = SYSTEM_ACTION_TLS_ERROR_ID
    on_network_error: 'ActionHandlerSpec' = 'skip'
    on_disconnect: 'ActionHandlerSpec' = 'drop_request'

    @model_validator(mode='after')
    def _validate_payload(self) -> 'ProxyActionSpec':
        if self.id is not None and not self.id:
            raise ValueError('proxy action id must not be empty')
        if isinstance(self.request_modify, str) and not self.request_modify:
            raise ValueError('request mutator id must not be empty')
        if isinstance(self.response_modify, str) and not self.response_modify:
            raise ValueError('response mutator id must not be empty')
        for field_name in ('on_timeout', 'on_tls_error', 'on_network_error', 'on_disconnect'):
            handler = getattr(self, field_name)
            if isinstance(handler, str) and not handler:
                raise ValueError(f'{field_name} must not be empty')
        return self


ActionSpec = Annotated[
    ProxyActionSpec | MockActionSpec | RedirectActionSpec,
    Field(discriminator='do'),
]
ActionHandlerSpec: TypeAlias = ActionCommand | str | ActionSpec
RouteActionEntry: TypeAlias = str | ActionSpec

ProxyActionSpec.model_rebuild()
