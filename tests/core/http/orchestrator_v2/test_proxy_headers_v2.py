from __future__ import annotations

from minow.core.http.orchestrator_v2.helpers_io import proxy_request_headers
from minow.core.http.schemas.interaction import HttpRequest, HttpSocketAddress
from minow.core.http.schemas.interaction.common import HttpMethod, HttpProtocol


def test_proxy_request_headers_strip_transport_and_host_headers() -> None:
    request = HttpRequest(
        path='/echo',
        socket_address=HttpSocketAddress(host='minow.local', port=8011, scheme=HttpProtocol.HTTP),
        method=HttpMethod.POST,
        headers={
            'host': ['minow.local:8011'],
            'content-length': ['123'],
            'content-encoding': ['gzip'],
            'connection': ['keep-alive'],
            'x-tenant': ['qa'],
            'content-type': ['application/json'],
        },
        query_params={},
        body=None,
    )

    headers = proxy_request_headers(request)
    lowered = {k: v for (k, v) in headers}

    assert 'host' not in lowered
    assert 'content-length' not in lowered
    assert 'content-encoding' not in lowered
    assert 'connection' not in lowered
    assert lowered['x-tenant'] == 'qa'
    assert lowered['content-type'] == 'application/json'
