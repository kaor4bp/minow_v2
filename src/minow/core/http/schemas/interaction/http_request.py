from __future__ import annotations

from pydantic import Field

from minow.core.bases.base_schema import BaseSchema
from minow.core.http.schemas.interaction.common import HttpMethod
from minow.core.http.schemas.interaction.http_content import HttpContent
from minow.core.http.schemas.interaction.http_socket_address import HttpSocketAddress


class HttpRequest(BaseSchema):
    path: str
    socket_address: HttpSocketAddress | None
    method: HttpMethod
    headers: dict[str, list[str]]
    query_params: dict[str, list[str]]
    body: HttpContent | None = Field(default=None, discriminator='type_of')
    http_version: str = 'HTTP/1.1'
