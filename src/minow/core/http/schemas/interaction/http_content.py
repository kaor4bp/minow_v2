from __future__ import annotations

from typing import Literal

from minow.core.bases.base_schema import BaseSchema


class BaseHttpContent(BaseSchema):
    type_of: str
    file_id: str | None = None
    raw: str | None = None
    compression: str | None = None


class HttpBinaryContent(BaseHttpContent):
    type_of: Literal['BINARY'] = 'BINARY'


class HttpJsonContent(BaseHttpContent):
    type_of: Literal['JSON'] = 'JSON'
    encoding: str


class HttpXmlContent(BaseHttpContent):
    type_of: Literal['XML'] = 'XML'
    encoding: str


class HttpTextContent(BaseHttpContent):
    type_of: Literal['TEXT'] = 'TEXT'
    encoding: str


class HttpContentEmpty(BaseHttpContent):
    type_of: Literal['EMPTY'] = 'EMPTY'


HttpContent = HttpBinaryContent | HttpJsonContent | HttpXmlContent | HttpTextContent | HttpContentEmpty
