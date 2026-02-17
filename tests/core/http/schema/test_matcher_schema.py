from __future__ import annotations

import pytest
from pydantic import ValidationError

from minow.core.http.schemas.routes.matcher import HttpRequestMatcherSpec, HttpResponseMatcherSpec


def test_request_matcher_accepts_headers_and_query_strict_maps() -> None:
    spec = HttpRequestMatcherSpec.model_validate(
        {
            'path': '/orders',
            'headers': {
                'x-tenant': 'qa',
                'x-scope': ['read', 'write'],
            },
            'query': {
                'tenant': 'qa',
                'ids': ['1', '2'],
            },
        }
    )
    assert len(spec.headers) == 2
    assert spec.headers[0].key == 'x-tenant'
    assert spec.headers[0].exact == 'qa'
    assert spec.headers[1].key == 'x-scope'
    assert spec.headers[1].exact == ['read', 'write']
    assert len(spec.query) == 2
    assert spec.query[0].key == 'tenant'
    assert spec.query[0].exact == 'qa'
    assert spec.query[1].key == 'ids'
    assert spec.query[1].exact == ['1', '2']


def test_response_matcher_accepts_headers_strict_map() -> None:
    spec = HttpResponseMatcherSpec.model_validate(
        {
            'status_code': {'eq': 200},
            'headers': {
                'x-upstream': 'primary',
                'x-tags': ['a', 'b'],
            },
        }
    )
    assert len(spec.headers) == 2
    assert spec.headers[0].exact == 'primary'
    assert spec.headers[1].exact == ['a', 'b']


def test_request_matcher_rejects_legacy_cast_in_header_matcher() -> None:
    with pytest.raises(ValidationError, match='Extra inputs are not permitted'):
        HttpRequestMatcherSpec.model_validate(
            {
                'path': '/orders',
                'headers': [
                    {
                        'key': 'x-attempt',
                        'gte': 2,
                        'cast': 'int',
                    }
                ],
            }
        )
