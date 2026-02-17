from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from minow.core.schemas import StateMachineSpec
from minow.core.state_machine.backends import StateBackend
from minow.core.state_machine.models import StateRecord, TransitionResult, TransitionStatus


class StateMachineService:
    def __init__(
        self,
        *,
        backend: StateBackend,
        namespace: str = 'minow:state-machine',
        machines: dict[str, StateMachineSpec] | None = None,
        default_lock_wait_timeout_ms: int = 1_500,
        default_lock_lease_ms: int = 5_000,
        lock_poll_interval_ms: int = 25,
        selected_event_name: str = 'selected',
    ) -> None:
        self._backend = backend
        self._namespace = namespace
        self._machines: dict[str, StateMachineSpec] = dict(machines or {})
        self._default_lock_wait_timeout_ms = self._require_positive(
            default_lock_wait_timeout_ms, 'default_lock_wait_timeout_ms'
        )
        self._default_lock_lease_ms = self._require_positive(default_lock_lease_ms, 'default_lock_lease_ms')
        self._lock_poll_interval_ms = self._require_positive(lock_poll_interval_ms, 'lock_poll_interval_ms')
        if not selected_event_name:
            raise ValueError('selected_event_name must not be empty')
        self._selected_event_name = selected_event_name

    def register_machine(self, machine_id: str, machine: StateMachineSpec) -> None:
        if not machine_id:
            raise ValueError('machine_id must not be empty')
        self._machines[machine_id] = machine

    def register_machines(self, machines: dict[str, StateMachineSpec]) -> None:
        for machine_id, machine in machines.items():
            self.register_machine(machine_id, machine)

    async def get_state(
        self,
        machine_id: str,
        subject_id: str,
        *,
        create_if_missing: bool = False,
        wait_for_unlock: bool = True,
        lock_wait_timeout_ms: int | None = None,
        lock_poll_interval_ms: int | None = None,
        lock_owner: str | None = None,
    ) -> StateRecord | None:
        return await asyncio.to_thread(
            self._sync_get_state,
            machine_id,
            subject_id,
            create_if_missing,
            wait_for_unlock,
            lock_wait_timeout_ms,
            lock_poll_interval_ms,
            lock_owner,
        )

    async def ensure_state(self, machine_id: str, subject_id: str) -> StateRecord:
        state = await self.get_state(machine_id, subject_id, create_if_missing=True)
        if state is None:
            raise RuntimeError('state must exist after ensure_state')
        return state

    async def transition(
        self,
        *,
        machine_id: str,
        subject_id: str,
        event: str,
        expected_phase: str | None = None,
        expected_revision: int | None = None,
        create_if_missing: bool = True,
        wait_for_unlock: bool = True,
        lock_wait_timeout_ms: int | None = None,
        lock_poll_interval_ms: int | None = None,
        lock_lease_ms: int | None = None,
        lock_owner: str | None = None,
        auto_lock_on_selected: bool = True,
    ) -> TransitionResult:
        if not event:
            raise ValueError('event must not be empty')
        if auto_lock_on_selected and event == self._selected_event_name and lock_owner is None:
            lock_owner = self._generate_system_lock_owner()
        return await asyncio.to_thread(
            self._sync_transition,
            machine_id,
            subject_id,
            event,
            expected_phase,
            expected_revision,
            create_if_missing,
            wait_for_unlock,
            lock_wait_timeout_ms,
            lock_poll_interval_ms,
            lock_lease_ms,
            lock_owner,
            auto_lock_on_selected,
        )

    async def set_phase(
        self,
        *,
        machine_id: str,
        subject_id: str,
        phase: str,
        expected_phase: str | None = None,
        expected_revision: int | None = None,
        create_if_missing: bool = True,
        wait_for_unlock: bool = True,
        lock_wait_timeout_ms: int | None = None,
        lock_poll_interval_ms: int | None = None,
        lock_owner: str | None = None,
    ) -> TransitionResult:
        if not phase:
            raise ValueError('phase must not be empty')
        return await asyncio.to_thread(
            self._sync_set_phase,
            machine_id,
            subject_id,
            phase,
            expected_phase,
            expected_revision,
            create_if_missing,
            wait_for_unlock,
            lock_wait_timeout_ms,
            lock_poll_interval_ms,
            lock_owner,
        )

    async def release_lock(
        self,
        *,
        machine_id: str,
        subject_id: str,
        lock_owner: str | None = None,
        force: bool = False,
    ) -> TransitionResult:
        return await asyncio.to_thread(
            self._sync_release_lock,
            machine_id,
            subject_id,
            lock_owner,
            force,
        )

    async def delete_state(self, machine_id: str, subject_id: str) -> bool:
        return await asyncio.to_thread(self._backend.delete, self._build_key(machine_id, subject_id))

    async def close(self) -> None:
        await asyncio.to_thread(self._backend.close)

    def _sync_get_state(
        self,
        machine_id: str,
        subject_id: str,
        create_if_missing: bool,
        wait_for_unlock: bool,
        lock_wait_timeout_ms: int | None,
        lock_poll_interval_ms: int | None,
        lock_owner: str | None,
    ) -> StateRecord | None:
        machine = self._machines.get(machine_id)
        if machine is None:
            return None

        timeout_ms = self._resolve_wait_timeout_ms(lock_wait_timeout_ms)
        poll_interval_ms = self._resolve_poll_interval_ms(lock_poll_interval_ms)
        deadline = time.monotonic() + (timeout_ms / 1_000.0)
        key = self._build_key(machine_id, subject_id)

        while True:
            with self._backend.transaction():
                payload = self._backend.get(key)
                if payload is None:
                    if not create_if_missing:
                        return None
                    now = datetime.now(timezone.utc)
                    payload = self._new_payload(
                        machine_id=machine_id,
                        subject_id=subject_id,
                        phase=machine.initial,
                        revision=0,
                        now=now,
                        lock=None,
                    )
                    self._backend.set(key, payload)

                now = datetime.now(timezone.utc)
                active_lock = self._active_lock(payload, now=now, purge_expired=True)
                if active_lock is None or active_lock[0] == lock_owner:
                    return self._payload_to_record(payload)

            if not wait_for_unlock:
                return self._payload_to_record(payload)
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f'state lock wait timeout for machine={machine_id!r}, subject={subject_id!r}, '
                    f'owner={active_lock[0]!r}, timeout_ms={timeout_ms}'
                )
            time.sleep(poll_interval_ms / 1_000.0)

    def _sync_transition(
        self,
        machine_id: str,
        subject_id: str,
        event: str,
        expected_phase: str | None,
        expected_revision: int | None,
        create_if_missing: bool,
        wait_for_unlock: bool,
        lock_wait_timeout_ms: int | None,
        lock_poll_interval_ms: int | None,
        lock_lease_ms: int | None,
        lock_owner: str | None,
        auto_lock_on_selected: bool,
    ) -> TransitionResult:
        timeout_ms = self._resolve_wait_timeout_ms(lock_wait_timeout_ms)
        poll_interval_ms = self._resolve_poll_interval_ms(lock_poll_interval_ms)
        lease_ms = self._resolve_lock_lease_ms(lock_lease_ms)
        deadline = time.monotonic() + (timeout_ms / 1_000.0)

        while True:
            result = self._sync_transition_once(
                machine_id=machine_id,
                subject_id=subject_id,
                event=event,
                expected_phase=expected_phase,
                expected_revision=expected_revision,
                create_if_missing=create_if_missing,
                lock_lease_ms=lease_ms,
                lock_owner=lock_owner,
                auto_lock_on_selected=auto_lock_on_selected,
            )
            if result.status != TransitionStatus.LOCKED:
                return result
            if not wait_for_unlock:
                return result
            if time.monotonic() >= deadline:
                return TransitionResult(
                    status=TransitionStatus.LOCK_TIMEOUT,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    previous_phase=result.previous_phase,
                    current_phase=result.current_phase,
                    revision=result.revision,
                    updated_at=result.updated_at,
                    message=f'state lock wait timeout after {timeout_ms}ms',
                    lock_owner=result.lock_owner,
                    lock_expires_at=result.lock_expires_at,
                )
            time.sleep(poll_interval_ms / 1_000.0)

    def _sync_transition_once(
        self,
        *,
        machine_id: str,
        subject_id: str,
        event: str,
        expected_phase: str | None,
        expected_revision: int | None,
        create_if_missing: bool,
        lock_lease_ms: int,
        lock_owner: str | None,
        auto_lock_on_selected: bool,
    ) -> TransitionResult:
        machine = self._machines.get(machine_id)
        if machine is None:
            return TransitionResult(
                status=TransitionStatus.MACHINE_NOT_FOUND,
                machine_id=machine_id,
                subject_id=subject_id,
                previous_phase=None,
                current_phase=None,
                revision=None,
                updated_at=None,
                message='state machine is not registered',
            )

        key = self._build_key(machine_id, subject_id)
        with self._backend.transaction():
            payload = self._backend.get(key)
            if payload is None:
                if not create_if_missing:
                    return TransitionResult(
                        status=TransitionStatus.STATE_NOT_FOUND,
                        machine_id=machine_id,
                        subject_id=subject_id,
                        previous_phase=None,
                        current_phase=None,
                        revision=None,
                        updated_at=None,
                        message='state is missing',
                    )
                now = datetime.now(timezone.utc)
                payload = self._new_payload(
                    machine_id=machine_id,
                    subject_id=subject_id,
                    phase=machine.initial,
                    revision=0,
                    now=now,
                    lock=None,
                )
                self._backend.set(key, payload)

            now = datetime.now(timezone.utc)
            prev_phase = str(payload['phase'])
            prev_revision = int(payload['revision'])

            active_lock = self._active_lock(payload, now=now, purge_expired=True)
            if active_lock is not None and active_lock[0] != lock_owner:
                return self._result_from_payload(
                    status=TransitionStatus.LOCKED,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message='state is locked by another owner',
                )

            if expected_phase is not None and prev_phase != expected_phase:
                return self._result_from_payload(
                    status=TransitionStatus.PHASE_MISMATCH,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'expected phase={expected_phase!r}, got {prev_phase!r}',
                )
            if expected_revision is not None and prev_revision != expected_revision:
                return self._result_from_payload(
                    status=TransitionStatus.REVISION_MISMATCH,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'expected revision={expected_revision}, got {prev_revision}',
                )

            phase_spec = machine.phases.get(prev_phase)
            if phase_spec is None:
                return self._result_from_payload(
                    status=TransitionStatus.INVALID_STATE,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'phase {prev_phase!r} is not defined in machine',
                )

            next_phase = phase_spec.on.get(event)
            if next_phase is None:
                return self._result_from_payload(
                    status=TransitionStatus.EVENT_NOT_ALLOWED,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'event {event!r} is not allowed for phase {prev_phase!r}',
                )
            if next_phase not in machine.phases:
                return self._result_from_payload(
                    status=TransitionStatus.INVALID_TRANSITION,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'target phase {next_phase!r} is not defined in machine',
                )

            lock_payload = payload.get('lock')
            if auto_lock_on_selected and event == self._selected_event_name:
                owner = lock_owner if lock_owner is not None else self._generate_system_lock_owner()
                lock_payload = self._make_lock_payload(owner=owner, now=now, lease_ms=lock_lease_ms)

            next_payload = self._new_payload(
                machine_id=machine_id,
                subject_id=subject_id,
                phase=next_phase,
                revision=prev_revision + 1,
                now=now,
                lock=lock_payload,
            )
            self._backend.set(key, next_payload)
            return self._result_from_payload(
                status=TransitionStatus.APPLIED,
                machine_id=machine_id,
                subject_id=subject_id,
                payload=next_payload,
                previous_phase=prev_phase,
            )

    def _sync_set_phase(
        self,
        machine_id: str,
        subject_id: str,
        phase: str,
        expected_phase: str | None,
        expected_revision: int | None,
        create_if_missing: bool,
        wait_for_unlock: bool,
        lock_wait_timeout_ms: int | None,
        lock_poll_interval_ms: int | None,
        lock_owner: str | None,
    ) -> TransitionResult:
        timeout_ms = self._resolve_wait_timeout_ms(lock_wait_timeout_ms)
        poll_interval_ms = self._resolve_poll_interval_ms(lock_poll_interval_ms)
        deadline = time.monotonic() + (timeout_ms / 1_000.0)

        while True:
            result = self._sync_set_phase_once(
                machine_id=machine_id,
                subject_id=subject_id,
                phase=phase,
                expected_phase=expected_phase,
                expected_revision=expected_revision,
                create_if_missing=create_if_missing,
                lock_owner=lock_owner,
            )
            if result.status != TransitionStatus.LOCKED:
                return result
            if not wait_for_unlock:
                return result
            if time.monotonic() >= deadline:
                return TransitionResult(
                    status=TransitionStatus.LOCK_TIMEOUT,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    previous_phase=result.previous_phase,
                    current_phase=result.current_phase,
                    revision=result.revision,
                    updated_at=result.updated_at,
                    message=f'state lock wait timeout after {timeout_ms}ms',
                    lock_owner=result.lock_owner,
                    lock_expires_at=result.lock_expires_at,
                )
            time.sleep(poll_interval_ms / 1_000.0)

    def _sync_set_phase_once(
        self,
        *,
        machine_id: str,
        subject_id: str,
        phase: str,
        expected_phase: str | None,
        expected_revision: int | None,
        create_if_missing: bool,
        lock_owner: str | None,
    ) -> TransitionResult:
        machine = self._machines.get(machine_id)
        if machine is None:
            return TransitionResult(
                status=TransitionStatus.MACHINE_NOT_FOUND,
                machine_id=machine_id,
                subject_id=subject_id,
                previous_phase=None,
                current_phase=None,
                revision=None,
                updated_at=None,
                message='state machine is not registered',
            )
        if phase not in machine.phases:
            return TransitionResult(
                status=TransitionStatus.INVALID_TRANSITION,
                machine_id=machine_id,
                subject_id=subject_id,
                previous_phase=None,
                current_phase=None,
                revision=None,
                updated_at=None,
                message=f'target phase {phase!r} is not defined in machine',
            )

        key = self._build_key(machine_id, subject_id)
        with self._backend.transaction():
            payload = self._backend.get(key)
            if payload is None:
                if not create_if_missing:
                    return TransitionResult(
                        status=TransitionStatus.STATE_NOT_FOUND,
                        machine_id=machine_id,
                        subject_id=subject_id,
                        previous_phase=None,
                        current_phase=None,
                        revision=None,
                        updated_at=None,
                        message='state is missing',
                    )
                now = datetime.now(timezone.utc)
                payload = self._new_payload(
                    machine_id=machine_id,
                    subject_id=subject_id,
                    phase=machine.initial,
                    revision=0,
                    now=now,
                    lock=None,
                )
                self._backend.set(key, payload)

            now = datetime.now(timezone.utc)
            prev_phase = str(payload['phase'])
            prev_revision = int(payload['revision'])

            active_lock = self._active_lock(payload, now=now, purge_expired=True)
            if active_lock is not None and active_lock[0] != lock_owner:
                return self._result_from_payload(
                    status=TransitionStatus.LOCKED,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message='state is locked by another owner',
                )

            if expected_phase is not None and prev_phase != expected_phase:
                return self._result_from_payload(
                    status=TransitionStatus.PHASE_MISMATCH,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'expected phase={expected_phase!r}, got {prev_phase!r}',
                )
            if expected_revision is not None and prev_revision != expected_revision:
                return self._result_from_payload(
                    status=TransitionStatus.REVISION_MISMATCH,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'expected revision={expected_revision}, got {prev_revision}',
                )

            next_payload = self._new_payload(
                machine_id=machine_id,
                subject_id=subject_id,
                phase=phase,
                revision=prev_revision + 1,
                now=now,
                lock=payload.get('lock'),
            )
            self._backend.set(key, next_payload)
            return self._result_from_payload(
                status=TransitionStatus.APPLIED,
                machine_id=machine_id,
                subject_id=subject_id,
                payload=next_payload,
                previous_phase=prev_phase,
            )

    def _sync_release_lock(
        self,
        machine_id: str,
        subject_id: str,
        lock_owner: str | None,
        force: bool,
    ) -> TransitionResult:
        machine = self._machines.get(machine_id)
        if machine is None:
            return TransitionResult(
                status=TransitionStatus.MACHINE_NOT_FOUND,
                machine_id=machine_id,
                subject_id=subject_id,
                previous_phase=None,
                current_phase=None,
                revision=None,
                updated_at=None,
                message='state machine is not registered',
            )
        key = self._build_key(machine_id, subject_id)
        with self._backend.transaction():
            payload = self._backend.get(key)
            if payload is None:
                return TransitionResult(
                    status=TransitionStatus.STATE_NOT_FOUND,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    previous_phase=None,
                    current_phase=None,
                    revision=None,
                    updated_at=None,
                    message='state is missing',
                )

            now = datetime.now(timezone.utc)
            prev_phase = str(payload['phase'])
            prev_revision = int(payload['revision'])
            active_lock = self._active_lock(payload, now=now, purge_expired=True)
            if active_lock is None:
                return self._result_from_payload(
                    status=TransitionStatus.LOCK_NOT_HELD,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message='state lock is not held',
                )
            current_owner, _ = active_lock
            if not force and (lock_owner is None or current_owner != lock_owner):
                return self._result_from_payload(
                    status=TransitionStatus.LOCK_NOT_OWNER,
                    machine_id=machine_id,
                    subject_id=subject_id,
                    payload=payload,
                    previous_phase=prev_phase,
                    message=f'lock owner mismatch: expected {lock_owner!r}, current {current_owner!r}',
                )

            next_payload = self._new_payload(
                machine_id=machine_id,
                subject_id=subject_id,
                phase=prev_phase,
                revision=prev_revision + 1,
                now=now,
                lock=None,
            )
            self._backend.set(key, next_payload)
            return self._result_from_payload(
                status=TransitionStatus.LOCK_RELEASED,
                machine_id=machine_id,
                subject_id=subject_id,
                payload=next_payload,
                previous_phase=prev_phase,
            )

    def _build_key(self, machine_id: str, subject_id: str) -> str:
        return f'{self._namespace}:{machine_id}:{subject_id}'

    @staticmethod
    def _new_payload(
        *,
        machine_id: str,
        subject_id: str,
        phase: str,
        revision: int,
        now: datetime,
        lock: dict[str, Any] | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            'machine_id': machine_id,
            'subject_id': subject_id,
            'phase': phase,
            'revision': revision,
            'updated_at': now.isoformat(),
        }
        if lock is not None:
            payload['lock'] = lock
        return payload

    @staticmethod
    def _payload_to_record(payload: dict[str, Any]) -> StateRecord:
        return StateRecord(
            machine_id=str(payload['machine_id']),
            subject_id=str(payload['subject_id']),
            phase=str(payload['phase']),
            revision=int(payload['revision']),
            updated_at=datetime.fromisoformat(str(payload['updated_at'])),
        )

    @classmethod
    def _result_from_payload(
        cls,
        *,
        status: TransitionStatus,
        machine_id: str,
        subject_id: str,
        payload: dict[str, Any],
        previous_phase: str | None,
        message: str | None = None,
    ) -> TransitionResult:
        record = cls._payload_to_record(payload)
        lock_owner, lock_expires_at = cls._lock_snapshot(payload)
        return TransitionResult(
            status=status,
            machine_id=machine_id,
            subject_id=subject_id,
            previous_phase=previous_phase,
            current_phase=record.phase,
            revision=record.revision,
            updated_at=record.updated_at,
            message=message,
            lock_owner=lock_owner,
            lock_expires_at=lock_expires_at,
        )

    @staticmethod
    def _require_positive(value: int, field_name: str) -> int:
        if value <= 0:
            raise ValueError(f'{field_name} must be > 0')
        return value

    def _resolve_wait_timeout_ms(self, value: int | None) -> int:
        if value is None:
            return self._default_lock_wait_timeout_ms
        return self._require_positive(value, 'lock_wait_timeout_ms')

    def _resolve_lock_lease_ms(self, value: int | None) -> int:
        if value is None:
            return self._default_lock_lease_ms
        return self._require_positive(value, 'lock_lease_ms')

    def _resolve_poll_interval_ms(self, value: int | None) -> int:
        if value is None:
            return self._lock_poll_interval_ms
        return self._require_positive(value, 'lock_poll_interval_ms')

    @staticmethod
    def _make_lock_payload(*, owner: str, now: datetime, lease_ms: int) -> dict[str, str]:
        expires_at = now + timedelta(milliseconds=lease_ms)
        return {
            'owner': owner,
            'expires_at': expires_at.isoformat(),
        }

    @staticmethod
    def _lock_snapshot(payload: dict[str, Any]) -> tuple[str | None, datetime | None]:
        lock = payload.get('lock')
        if not isinstance(lock, dict):
            return None, None
        owner = lock.get('owner')
        expires = lock.get('expires_at')
        if not isinstance(owner, str) or not owner:
            return None, None
        if not isinstance(expires, str):
            return owner, None
        try:
            return owner, datetime.fromisoformat(expires)
        except ValueError:
            return owner, None

    @classmethod
    def _active_lock(
        cls,
        payload: dict[str, Any],
        *,
        now: datetime,
        purge_expired: bool,
    ) -> tuple[str, datetime] | None:
        owner, expires_at = cls._lock_snapshot(payload)
        if owner is None or expires_at is None:
            if purge_expired:
                payload.pop('lock', None)
            return None
        if expires_at <= now:
            if purge_expired:
                payload.pop('lock', None)
            return None
        return owner, expires_at

    @staticmethod
    def _generate_system_lock_owner() -> str:
        return f'system:{uuid4().hex}'
