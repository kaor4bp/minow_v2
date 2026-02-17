from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import JsonValue as PydanticJsonValue

JsonValue: TypeAlias = PydanticJsonValue
LogicalMode: TypeAlias = Literal['all', 'any']
NotFoundScope: TypeAlias = Literal['all', 'any']
DatasetResultShape: TypeAlias = Literal['flat', 'grouped']
