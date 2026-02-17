from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

JsonValue = str | int | float | bool | None | list[object] | dict[str, object]


@dataclass(slots=True)
class JsonPredicate:
    kind: Literal['json'] = 'json'
    path_engine: Literal['JSONPointer'] = 'JSONPointer'
    path: str | None = None
    rule_engine: Literal['JsonLogic'] = 'JsonLogic'
    rule: JsonValue = None


@dataclass(slots=True)
class PredicatesGroup:
    mode: Literal['all', 'any'] = 'all'
    items: list[JsonPredicate | 'PredicatesGroup'] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.mode not in {'all', 'any'}:
            raise ValueError(f'unsupported group mode: {self.mode}')
        for item in self.items:
            if not isinstance(item, (JsonPredicate, PredicatesGroup)):
                raise TypeError('PredicatesGroup.items must contain JsonPredicate or PredicatesGroup')


@dataclass(slots=True)
class RulePredicateSpec:
    rule_id: str
    allow_materialization: bool
    group: PredicatesGroup = field(default_factory=PredicatesGroup)
