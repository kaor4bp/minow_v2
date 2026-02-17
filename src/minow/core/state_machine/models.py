from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class TransitionStatus(StrEnum):
    APPLIED = 'APPLIED'
    MACHINE_NOT_FOUND = 'MACHINE_NOT_FOUND'
    STATE_NOT_FOUND = 'STATE_NOT_FOUND'
    PHASE_MISMATCH = 'PHASE_MISMATCH'
    REVISION_MISMATCH = 'REVISION_MISMATCH'
    EVENT_NOT_ALLOWED = 'EVENT_NOT_ALLOWED'
    INVALID_STATE = 'INVALID_STATE'
    INVALID_TRANSITION = 'INVALID_TRANSITION'
    LOCKED = 'LOCKED'
    LOCK_TIMEOUT = 'LOCK_TIMEOUT'
    LOCK_NOT_OWNER = 'LOCK_NOT_OWNER'
    LOCK_RELEASED = 'LOCK_RELEASED'
    LOCK_NOT_HELD = 'LOCK_NOT_HELD'


@dataclass(slots=True, frozen=True)
class StateRecord:
    machine_id: str
    subject_id: str
    phase: str
    revision: int
    updated_at: datetime


@dataclass(slots=True, frozen=True)
class TransitionResult:
    status: TransitionStatus
    machine_id: str
    subject_id: str
    previous_phase: str | None
    current_phase: str | None
    revision: int | None
    updated_at: datetime | None
    message: str | None = None
    lock_owner: str | None = None
    lock_expires_at: datetime | None = None

    @property
    def applied(self) -> bool:
        return self.status in {TransitionStatus.APPLIED, TransitionStatus.LOCK_RELEASED}
