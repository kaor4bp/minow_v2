from __future__ import annotations

from pydantic import Field, model_validator

from minow.core.schemas.base import CoreSchemaBaseModel


class StateLockConfigSpec(CoreSchemaBaseModel):
    wait_timeout_ms: int | None = Field(default=None, gt=0)
    lease_ms: int | None = Field(default=None, gt=0)
    poll_interval_ms: int | None = Field(default=None, gt=0)


class StatePhaseSpec(CoreSchemaBaseModel):
    on: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode='after')
    def _validate_transitions(self) -> 'StatePhaseSpec':
        if not self.on:
            raise ValueError('state phase transitions must not be empty')
        for event, next_phase in self.on.items():
            if not event:
                raise ValueError('state transition event must not be empty')
            if not next_phase:
                raise ValueError('state transition target phase must not be empty')
        return self


class StateMachineSpec(CoreSchemaBaseModel):
    initial: str
    phases: dict[str, StatePhaseSpec] = Field(default_factory=dict)
    lock: StateLockConfigSpec | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'StateMachineSpec':
        if not self.initial:
            raise ValueError('state machine initial must not be empty')
        if not self.phases:
            raise ValueError('state machine phases must not be empty')
        if self.initial not in self.phases:
            raise ValueError('state machine initial phase must exist in phases')
        return self


class StateSelectorSpec(CoreSchemaBaseModel):
    machine: str | StateMachineSpec
    allow_phases: list[str] = Field(default_factory=list)
    phase_overrides: dict[str, dict[str, str]] = Field(default_factory=dict)
    lock: StateLockConfigSpec | None = None

    @model_validator(mode='after')
    def _validate_payload(self) -> 'StateSelectorSpec':
        if isinstance(self.machine, str) and not self.machine:
            raise ValueError('state machine id must not be empty')
        if self.allow_phases and len(set(self.allow_phases)) != len(self.allow_phases):
            raise ValueError('allow_phases must not contain duplicates')
        for phase, overrides in self.phase_overrides.items():
            if not phase:
                raise ValueError('phase_overrides key must not be empty')
            if not overrides:
                raise ValueError('phase_overrides map must not be empty')
            for event, next_phase in overrides.items():
                if not event:
                    raise ValueError('phase override event must not be empty')
                if not next_phase:
                    raise ValueError('phase override target phase must not be empty')
        return self
