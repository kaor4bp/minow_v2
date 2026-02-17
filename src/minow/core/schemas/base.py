from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CoreSchemaBaseModel(BaseModel):
    model_config = ConfigDict(extra='forbid')
