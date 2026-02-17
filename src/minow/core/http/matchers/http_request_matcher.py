from __future__ import annotations

from enum import StrEnum

from minow.core.http.matchers.base_http_request_matcher import BaseHttpRequestMatcher
from minow.core.predicates.text import StringRegex


class LocationType(StrEnum):
    EXACT_MATCH = 'EXACT_MATCH'
    PRIORITY_PREFIX = 'PRIORITY_PREFIX'
    REGEX_CASE_SENSITIVE = 'REGEX_CASE_SENSITIVE'
    REGEX_CASE_INSENSITIVE = 'REGEX_CASE_INSENSITIVE'
    LONGEST_PREFIX = 'LONGEST_PREFIX'


class HttpRequestMatcher(BaseHttpRequestMatcher):
    location: str
    location_type: LocationType | None = None
    host: str | StringRegex | None = None
