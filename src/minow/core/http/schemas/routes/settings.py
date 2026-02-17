from __future__ import annotations

from typing import Literal

from pydantic import Field

from minow.core.schemas.base import CoreSchemaBaseModel
from minow.core.schemas.state import StateLockConfigSpec
from minow.core.schemas.types import NotFoundScope


class RoutingSettingsSpec(CoreSchemaBaseModel):
    tiebreak: Literal['route_rank_then_priority_then_rule_order'] = 'route_rank_then_priority_then_rule_order'


class BudgetDefaultsSpec(CoreSchemaBaseModel):
    max_body_bytes: int | None = Field(default=None, gt=0)
    max_spool_bytes: int | None = Field(default=None, gt=0)
    max_action_time_ms: int | None = Field(default=None, gt=0)
    max_rule_time_ms: int | None = Field(default=None, gt=0)
    max_store_lookup_keys: int | None = Field(default=None, gt=0)


class EgressPolicySpec(CoreSchemaBaseModel):
    allowed_hosts: list[str] = Field(default_factory=list)
    allowed_schemes: list[str] = Field(default_factory=list)


class DatasetLookupDefaultsSpec(CoreSchemaBaseModel):
    not_found_scope: NotFoundScope = 'all'


class SettingsSpec(CoreSchemaBaseModel):
    routing: RoutingSettingsSpec | None = None
    budget_defaults: BudgetDefaultsSpec | None = None
    egress_policy: EgressPolicySpec | None = None
    state_lock_defaults: StateLockConfigSpec | None = None
    dataset_lookup_defaults: DatasetLookupDefaultsSpec | None = None
