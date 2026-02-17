from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class BasePredicate(BaseModel):
    model_config = ConfigDict(
        alias_generator=lambda field: f'${field}'.removesuffix('_'),
        populate_by_name=True,
    )
