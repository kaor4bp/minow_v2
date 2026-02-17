from __future__ import annotations

from pydantic import BaseModel

from minow.core.http.schemas.interaction.common import HttpMethod, HttpProtocol
from minow.core.predicates.objects import KeyListOfValuesContainsPredicate, KeyListOfValuesEqualToPredicate


class BaseHttpRequestMatcher(BaseModel):
    protocol: HttpProtocol | None = None
    port: int | None = None
    method: HttpMethod | set[HttpMethod] | None = None

    headers: list[KeyListOfValuesEqualToPredicate | KeyListOfValuesContainsPredicate] | None = None
    query_params: list[KeyListOfValuesEqualToPredicate | KeyListOfValuesContainsPredicate] | None = None
