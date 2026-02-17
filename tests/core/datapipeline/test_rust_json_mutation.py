from __future__ import annotations

import gzip
import json
import zlib

import brotli
import pytest

from minow.core.datapipeline import GLOBAL_RUST_DATAPIPELINE_FACADE
from minow.core.datapipeline.rust_dataplane import get_rust_datapipeline_lib
from minow.core.datapipeline.types import SpoolResult


def _ensure_rust_available(monkeypatch: pytest.MonkeyPatch) -> None:
    if get_rust_datapipeline_lib() is None:
        pytest.skip('rust datapipeline library is unavailable in test environment')


@pytest.mark.asyncio
async def test_mutate_json_body_set_and_remove_pointer(monkeypatch: pytest.MonkeyPatch) -> None:
    _ensure_rust_available(monkeypatch)
    source = json.dumps({'order': {'id': 1, 'state': 'created', 'temp': True}}).encode('utf-8')
    spool = SpoolResult(total_bytes=len(source), in_memory=source)

    mutated = await GLOBAL_RUST_DATAPIPELINE_FACADE.mutate_json_body(
        spool=spool,
        body_ops={'/order/state': 'approved', '/order/flag': True, '/order/temp': None},
        content_type='application/json; charset=utf-8',
        output_content_encoding=None,
        output_charset=None,
        spool_memory_limit_bytes=2 * 1024 * 1024,
        temp_dir=None,
        rust_push_timeout_ms=30_000,
        max_body_bytes=None,
    )

    payload = json.loads(mutated.decode('utf-8'))
    assert payload['order']['id'] == 1
    assert payload['order']['state'] == 'approved'
    assert payload['order']['flag'] is True
    assert payload['order']['temp'] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ('encoding', 'decode_fn'),
    [
        ('gzip', gzip.decompress),
        ('deflate', zlib.decompress),
        ('br', brotli.decompress),
    ],
)
async def test_mutate_json_body_supports_compressed_output(
    monkeypatch: pytest.MonkeyPatch,
    encoding: str,
    decode_fn,
) -> None:
    _ensure_rust_available(monkeypatch)
    source = json.dumps({'hello': 'world'}).encode('utf-8')
    spool = SpoolResult(total_bytes=len(source), in_memory=source)

    mutated = await GLOBAL_RUST_DATAPIPELINE_FACADE.mutate_json_body(
        spool=spool,
        body_ops={'/hello': 'minow'},
        content_type='application/json; charset=utf-8',
        output_content_encoding=encoding,
        output_charset=None,
        spool_memory_limit_bytes=2 * 1024 * 1024,
        temp_dir=None,
        rust_push_timeout_ms=30_000,
        max_body_bytes=None,
    )

    decoded = decode_fn(mutated)
    payload = json.loads(decoded.decode('utf-8'))
    assert payload == {'hello': 'minow'}
