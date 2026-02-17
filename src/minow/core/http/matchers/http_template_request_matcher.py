from __future__ import annotations

from minow.core.http.matchers.base_http_request_matcher import BaseHttpRequestMatcher


class HttpTemplateRequestMatcher(BaseHttpRequestMatcher):
    path: str
    host: str | None = None
