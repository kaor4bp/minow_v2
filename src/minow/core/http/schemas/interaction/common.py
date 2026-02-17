from __future__ import annotations

from enum import StrEnum


class HttpMethod(StrEnum):
    GET = 'GET'
    POST = 'POST'
    PUT = 'PUT'
    DELETE = 'DELETE'
    PATCH = 'PATCH'
    HEAD = 'HEAD'
    OPTIONS = 'OPTIONS'
    TRACE = 'TRACE'


class HttpContentType(StrEnum):
    BINARY = 'BINARY'
    XML = 'XML'
    JSON = 'JSON'
    TEXT = 'TEXT'
    EMPTY = 'EMPTY'


class HttpProtocol(StrEnum):
    HTTP = 'HTTP'
    HTTPS = 'HTTPS'
