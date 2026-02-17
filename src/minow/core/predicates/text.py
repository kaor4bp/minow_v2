from __future__ import annotations

from typing import Union

from minow.core.predicates.base_predicate import BasePredicate


class StringEqualTo(BasePredicate):
    eq: str


class StringNotEqualTo(BasePredicate):
    neq: str


class StringContains(BasePredicate):
    contains: str


class StringNotContains(BasePredicate):
    not_contains: str


class StringRegex(BasePredicate):
    regex: str


class StringNotRegex(BasePredicate):
    not_regex: str


class StringIn(BasePredicate):
    in_: list[str]


class StringNotIn(BasePredicate):
    not_in: list[str]


t_StringPredicate = Union[
    StringEqualTo,
    StringNotEqualTo,
    StringContains,
    StringNotContains,
    StringRegex,
    StringNotRegex,
    StringIn,
    StringNotIn,
]
