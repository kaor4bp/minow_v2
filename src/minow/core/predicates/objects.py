from __future__ import annotations

from minow.core.predicates.base_predicate import BasePredicate
from minow.core.predicates.text import t_StringPredicate


class KeyListOfValuesEqualToPredicate(BasePredicate):
    key: str | t_StringPredicate
    equal_to: list[str | t_StringPredicate]


class KeyListOfValuesContainsPredicate(BasePredicate):
    key: str | t_StringPredicate
    contains: list[str | t_StringPredicate]
