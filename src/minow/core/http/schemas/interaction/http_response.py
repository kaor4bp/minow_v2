from __future__ import annotations

from pydantic import Field

from minow.core.bases.base_schema import BaseSchema
from minow.core.http.schemas.interaction.http_content import HttpContent
from minow.core.http.schemas.interaction.http_socket_address import HttpSocketAddress


class HttpResponse(BaseSchema):
    path: str
    query_params: dict[str, list[str]]
    socket_address: HttpSocketAddress | None = None
    headers: dict[str, list[str]]
    status_code: int
    charset_encoding: str | None = None
    elapsed: float
    encoding: str | None = None
    content: HttpContent = Field(discriminator='type_of')
    cookies: dict[str, str]
    http_version: str = 'HTTP/1.1'
