from __future__ import annotations

from minow.core.http.orchestrator_v2.helpers_io import apply_cors_patch


def test_apply_cors_patch_sets_expected_headers() -> None:
    headers = {'content-type': 'application/json'}
    apply_cors_patch(headers)

    assert headers['access-control-allow-origin'] == '*'
    assert headers['access-control-allow-methods'] == 'GET,POST,PUT,PATCH,DELETE,OPTIONS,HEAD'
    assert headers['access-control-allow-headers'] == '*'
    assert headers['access-control-expose-headers'] == '*'
    assert headers['content-type'] == 'application/json'
