from __future__ import annotations

import gzip
import json
import zlib

import brotli
import httpx
import pytest
from fastapi import HTTPException

from minow.core.datapipeline.rust_dataplane import get_rust_datapipeline_lib
from minow.core.http.orchestrator_v2 import HttpDataOrchestratorV2
from minow.core.http.routing import RouterEngine, RuleStorage
from minow.core.http.schemas.interaction import HttpRequest, HttpSocketAddress
from minow.core.http.schemas.interaction.common import HttpMethod, HttpProtocol
from minow.core.http.schemas.routes.document import HttpSchemaSpec


async def _chunked(data: bytes, size: int = 17):
    for offset in range(0, len(data), size):
        yield data[offset : offset + size]


def _make_request(*, path: str, encoding: str | None) -> HttpRequest:
    headers: dict[str, list[str]] = {'content-type': ['application/json; charset=utf-8']}
    if encoding is not None:
        headers['content-encoding'] = [encoding]

    return HttpRequest(
        path=path,
        socket_address=HttpSocketAddress(host='example.com', port=443, scheme=HttpProtocol.HTTPS),
        method=HttpMethod.POST,
        headers=headers,
        query_params={},
        body=None,
    )


def _require_rust_available(monkeypatch: pytest.MonkeyPatch) -> None:
    if get_rust_datapipeline_lib() is None:
        pytest.skip('rust datapipeline library is unavailable in test environment')


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('encoding', 'compress_fn'),
    [
        ('gzip', gzip.compress),
        ('deflate', zlib.compress),
        ('br', brotli.compress),
    ],
)
async def test_http_orchestrator_v2_selects_route_with_compressed_json_body(
    monkeypatch: pytest.MonkeyPatch,
    encoding: str,
    compress_fn,
) -> None:
    _require_rust_available(monkeypatch)

    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'route-json-42',
                    'match': {
                        'path': '/api/users',
                        'body': {
                            'allow_materialization': True,
                            'predicates': [
                                {
                                    'kind': 'json',
                                    'path_engine': 'JSONPointer',
                                    'path': '/user/id',
                                    'rule_engine': 'JsonLogic',
                                    'rule': {'==': [{'var': '@'}, 42]},
                                }
                            ],
                        },
                    },
                    'actions': [
                        {
                            'do': 'MOCK',
                            'response': {'status_code': 200, 'json': {'ok': True}},
                        }
                    ],
                }
            ],
        }
    )

    storage = RuleStorage()
    await storage.replace_schema(schema=schema, version=1)
    orchestrator = HttpDataOrchestratorV2(RouterEngine(storage))

    raw = json.dumps({'user': {'id': 42}}).encode('utf-8')
    compressed = compress_fn(raw)

    inbound = await orchestrator.process_request_body(
        _make_request(path='/api/users', encoding=encoding),
        _chunked(compressed),
    )

    assert inbound.selected_route_id == 'route-json-42'
    assert inbound.pipeline.matched_rule_ids == ['route-json-42']


@pytest.mark.asyncio
async def test_http_orchestrator_v2_returns_422_for_invalid_content_encoding(monkeypatch: pytest.MonkeyPatch) -> None:
    _require_rust_available(monkeypatch)

    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'route-invalid-encoding',
                    'match': {'path': '/api/users'},
                    'actions': [
                        {
                            'do': 'MOCK',
                            'response': {'status_code': 200, 'json': {'ok': True}},
                        }
                    ],
                }
            ],
        }
    )

    storage = RuleStorage()
    await storage.replace_schema(schema=schema, version=1)
    orchestrator = HttpDataOrchestratorV2(RouterEngine(storage))

    with pytest.raises(HTTPException) as exc_info:
        await orchestrator.handle_http_request(
            request=_make_request(path='/api/users', encoding='unsupported-encoding'),
            body_stream=_chunked(b'{"user":{"id":1}}'),
        )

    assert exc_info.value.status_code == 422


class _StaticProxyClient:
    def __init__(self, *, upstream_body: bytes, upstream_headers: dict[str, str]) -> None:
        self._upstream_body = upstream_body
        self._upstream_headers = upstream_headers

    def build_request(self, method: str, url: str, headers=None, params=None, content=None):  # noqa: ANN001
        request = httpx.Request(method=method, url=url, headers=headers, params=params)
        request.extensions['minow_content'] = content
        return request

    async def send(self, request: httpx.Request, stream: bool = False):  # noqa: FBT002
        _ = stream
        _ = request
        return _StaticUpstreamResponse(body=self._upstream_body, headers=self._upstream_headers)


class _StaticUpstreamResponse:
    def __init__(self, *, body: bytes, headers: dict[str, str]) -> None:
        self.status_code = 200
        self.headers = httpx.Headers(headers)
        self.url = httpx.URL('https://upstream.local/proxy')
        self._body = body

    async def aiter_raw(self, *, chunk_size: int):  # noqa: ARG002
        yield self._body

    async def aclose(self) -> None:
        return


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('encoding', 'compress_fn', 'decompress_fn'),
    [
        (None, lambda payload: payload, lambda payload: payload),
        ('gzip', gzip.compress, gzip.decompress),
        ('deflate', zlib.compress, zlib.decompress),
        ('br', brotli.compress, brotli.decompress),
    ],
)
async def test_http_orchestrator_v2_proxy_response_body_mutator_preserves_output_encoding(
    monkeypatch: pytest.MonkeyPatch,
    encoding: str | None,
    compress_fn,
    decompress_fn,
) -> None:
    _require_rust_available(monkeypatch)

    schema = HttpSchemaSpec.model_validate(
        {
            'schema_version': 3,
            'routes': [
                {
                    'id': 'route-proxy-mutated',
                    'match': {'path': '/proxy'},
                    'actions': [
                        {
                            'do': 'PROXY',
                            'request_modify': {'set_target': {'scheme': 'https', 'host': 'upstream.local'}},
                            'response_modify': {'body': {'/v': 2}},
                        }
                    ],
                }
            ],
        }
    )

    upstream_plain = b'{"v":1}'
    upstream_body = compress_fn(upstream_plain)
    upstream_headers = {'content-type': 'application/json; charset=utf-8'}
    if encoding is not None:
        upstream_headers['content-encoding'] = encoding

    storage = RuleStorage()
    await storage.replace_schema(schema=schema, version=1)
    orchestrator = HttpDataOrchestratorV2(
        RouterEngine(storage),
        proxy_http_client=_StaticProxyClient(upstream_body=upstream_body, upstream_headers=upstream_headers),
    )

    result = await orchestrator.handle_http_request(
        request=_make_request(path='/proxy', encoding=None),
        body_stream=_chunked(b'{"x":1}'),
    )

    assert result.response.status_code == 200
    decoded = decompress_fn(result.response.body)
    assert json.loads(decoded.decode('utf-8')) == {'v': 2}
    if encoding is not None:
        assert result.response.headers.get('content-encoding') == encoding
