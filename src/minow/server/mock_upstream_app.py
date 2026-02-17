from __future__ import annotations

import json
from collections.abc import AsyncIterable
from typing import Any

from fastapi import FastAPI, Request, Response
from starlette.responses import StreamingResponse


def create_mock_upstream_app() -> FastAPI:
    app = FastAPI(title='Minow Mock Upstream')

    @app.post('/upstream/echo')
    async def echo(request: Request) -> StreamingResponse:
        headers = {'content-type': request.headers.get('content-type', 'application/octet-stream')}
        return StreamingResponse(content=_stream_passthrough(request), status_code=200, headers=headers)

    @app.post('/upstream/ingest')
    async def ingest(request: Request) -> dict[str, Any]:
        total = 0
        async for chunk in request.stream():
            if not chunk:
                continue
            total += len(chunk)
        return {'ok': True, 'received_bytes': total}

    @app.post('/upstream/items')
    async def items(_: Request) -> Response:
        payload = {
            'items': [{'id': str(index), 'value': f'v{index}'} for index in range(1, 21)],
        }
        return Response(
            content=json.dumps(payload, separators=(',', ':')).encode('utf-8'),
            status_code=200,
            headers={'content-type': 'application/json', 'x-origin': 'qa'},
        )

    @app.post('/upstream/resp-match-ok')
    async def resp_match_ok(_: Request) -> Response:
        payload = {'result': {'ok': True, 'id': 42}}
        return Response(
            content=json.dumps(payload, separators=(',', ':')).encode('utf-8'),
            status_code=200,
            headers={'content-type': 'application/json', 'x-origin': 'qa'},
        )

    @app.post('/upstream/resp-match-bad')
    async def resp_match_bad(_: Request) -> Response:
        payload = {'result': {'ok': False, 'id': 42}}
        return Response(
            content=json.dumps(payload, separators=(',', ':')).encode('utf-8'),
            status_code=200,
            headers={'content-type': 'application/json', 'x-origin': 'qa'},
        )

    return app


async def _stream_passthrough(request: Request) -> AsyncIterable[bytes]:
    async for chunk in request.stream():
        if chunk:
            yield chunk
