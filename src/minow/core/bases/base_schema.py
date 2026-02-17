from __future__ import annotations

from typing import Any

from pydantic import BaseModel, GetJsonSchemaHandler
from pydantic_core import CoreSchema


class BaseSchema(BaseModel):
    def to_json_dict(self) -> dict[str, Any]:
        return self.model_dump(mode='json', exclude_unset=True)

    def to_json(self) -> str:
        return self.model_dump_json(indent=2, exclude_unset=True)

    @classmethod
    def __get_pydantic_json_schema__(cls, schema: CoreSchema, handler: GetJsonSchemaHandler) -> dict[str, Any]:
        json_schema = handler(schema)
        json_schema = handler.resolve_ref_schema(json_schema)

        if json_schema.get('properties'):
            for value in json_schema['properties'].values():
                if value.get('anyOf'):
                    value['oneOf'] = value.pop('anyOf')
                if value.get('items') and value['items'].get('anyOf'):
                    value['items']['oneOf'] = value['items'].pop('anyOf')

        return json_schema
