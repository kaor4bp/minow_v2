from __future__ import annotations

from pydantic import ConfigDict

from minow.core.bases.base_schema import BaseSchema
from minow.core.http.schemas.routes.document import HttpSchemaSpec


class RuleSnapshot(BaseSchema):
    model_config = ConfigDict(frozen=True)

    version: int
    rules_schema: HttpSchemaSpec


class CandidateMatch(BaseSchema):
    model_config = ConfigDict(frozen=True)

    route_id: str
    route_rank: int


class TapMatch(BaseSchema):
    model_config = ConfigDict(frozen=True)

    tap_id: str
