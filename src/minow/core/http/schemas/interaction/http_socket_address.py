from __future__ import annotations

from minow.core.bases.base_schema import BaseSchema
from minow.core.http.schemas.interaction.common import HttpProtocol


class HttpSocketAddress(BaseSchema):
    host: str
    port: int | None = None
    scheme: HttpProtocol
