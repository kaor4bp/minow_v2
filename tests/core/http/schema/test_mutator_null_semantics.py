from __future__ import annotations

import pytest
from pydantic import ValidationError

from minow.core.http.schemas.routes.operations import HttpRequestMutatorSpec, HttpResponseMutatorSpec, SetTargetSpec


def test_set_target_port_null_is_allowed_and_preserved_in_compact_dump() -> None:
    spec = SetTargetSpec.model_validate({'port': None})
    dumped = spec.model_dump(mode='json', exclude_none=True, exclude_defaults=True)
    assert dumped == {'port': None}


def test_set_target_scheme_null_is_rejected() -> None:
    with pytest.raises(ValidationError, match='set_target.scheme=null is not supported'):
        SetTargetSpec.model_validate({'scheme': None})


def test_set_target_host_null_is_rejected() -> None:
    with pytest.raises(ValidationError, match='set_target.host=null is not supported'):
        SetTargetSpec.model_validate({'host': None})


def test_set_target_path_null_is_rejected() -> None:
    with pytest.raises(ValidationError, match='set_target.path=null is not supported'):
        SetTargetSpec.model_validate({'path': None})


def test_request_mutator_rejects_null_set_headers_value() -> None:
    with pytest.raises(ValidationError, match='set_headers.x-test=null is not supported'):
        HttpRequestMutatorSpec.model_validate({'set_headers': {'x-test': None}})


def test_request_mutator_rejects_null_remove_query_item() -> None:
    with pytest.raises(ValidationError, match='remove_query\\[1\\]=null is not supported'):
        HttpRequestMutatorSpec.model_validate({'remove_query': ['ok', None]})


def test_response_mutator_rejects_null_set_headers_value() -> None:
    with pytest.raises(ValidationError, match='set_headers.x-test=null is not supported'):
        HttpResponseMutatorSpec.model_validate({'set_headers': {'x-test': None}})


def test_response_mutator_rejects_null_remove_headers_item() -> None:
    with pytest.raises(ValidationError, match='remove_headers\\[0\\]=null is not supported'):
        HttpResponseMutatorSpec.model_validate({'remove_headers': [None]})
