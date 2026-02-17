from __future__ import annotations

import pytest

from minow.core.http.orchestrator_v2.helpers_io import iter_upstream_chunks


class _FakeUpstream:
    def __init__(self) -> None:
        self.raw_called = False
        self.bytes_called = False
        self.closed = False

    async def aiter_raw(self, *, chunk_size: int):  # noqa: ARG002
        self.raw_called = True
        yield b'raw-1'
        yield b'raw-2'

    async def aiter_bytes(self, *, chunk_size: int):  # noqa: ARG002
        self.bytes_called = True
        yield b'decoded-1'

    async def aclose(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_iter_upstream_chunks_uses_raw_stream_and_closes_response() -> None:
    upstream = _FakeUpstream()
    chunks: list[bytes] = []
    async for chunk in iter_upstream_chunks(upstream):
        chunks.append(chunk)

    assert chunks == [b'raw-1', b'raw-2']
    assert upstream.raw_called is True
    assert upstream.bytes_called is False
    assert upstream.closed is True
