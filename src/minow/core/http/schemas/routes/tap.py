from __future__ import annotations

from pydantic import Field, model_validator

from minow.core.http.schemas.routes.matcher import HttpRequestMatcherSpec
from minow.core.schemas.base import CoreSchemaBaseModel


class HttpListenCaptureSpec(CoreSchemaBaseModel):
    request_body: bool = True
    response_body: bool = True


class HttpListenTapSpec(CoreSchemaBaseModel):
    id: str
    match: HttpRequestMatcherSpec
    capture: HttpListenCaptureSpec = Field(default_factory=HttpListenCaptureSpec)

    @model_validator(mode='after')
    def _validate_payload(self) -> 'HttpListenTapSpec':
        if not self.id:
            raise ValueError('listen tap id must not be empty')
        return self
