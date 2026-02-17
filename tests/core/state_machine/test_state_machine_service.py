from __future__ import annotations

import pytest

pytest.importorskip('diskcache')

from minow.core.schemas import StateMachineSpec, StatePhaseSpec
from minow.core.state_machine import DiskCacheStateBackend, StateMachineService, TransitionStatus


def _machine() -> StateMachineSpec:
    return StateMachineSpec(
        initial='STARTED',
        phases={
            'STARTED': StatePhaseSpec(on={'selected': 'IN_FLIGHT'}),
            'IN_FLIGHT': StatePhaseSpec(on={'success': 'DONE', 'failure': 'FAILED'}),
            'DONE': StatePhaseSpec(on={'selected': 'IN_FLIGHT'}),
            'FAILED': StatePhaseSpec(on={'selected': 'IN_FLIGHT'}),
        },
    )


@pytest.mark.asyncio
async def test_selected_event_auto_locks_state_and_requires_owner_for_followup(tmp_path) -> None:
    backend = DiskCacheStateBackend(str(tmp_path / 'state-lock-1'))
    service = StateMachineService(backend=backend, machines={'checkout': _machine()})

    selected = await service.transition(
        machine_id='checkout',
        subject_id='order-1',
        event='selected',
    )
    assert selected.status == TransitionStatus.APPLIED
    assert selected.current_phase == 'IN_FLIGHT'
    assert selected.lock_owner is not None
    assert selected.lock_expires_at is not None

    blocked = await service.transition(
        machine_id='checkout',
        subject_id='order-1',
        event='success',
        wait_for_unlock=False,
    )
    assert blocked.status == TransitionStatus.LOCKED

    applied = await service.transition(
        machine_id='checkout',
        subject_id='order-1',
        event='success',
        lock_owner=selected.lock_owner,
    )
    assert applied.status == TransitionStatus.APPLIED
    assert applied.current_phase == 'DONE'

    released = await service.release_lock(
        machine_id='checkout',
        subject_id='order-1',
        lock_owner=selected.lock_owner,
    )
    assert released.status == TransitionStatus.LOCK_RELEASED
    assert released.lock_owner is None

    await service.close()


@pytest.mark.asyncio
async def test_state_transition_waits_for_lock_and_times_out(tmp_path) -> None:
    backend = DiskCacheStateBackend(str(tmp_path / 'state-lock-2'))
    service = StateMachineService(
        backend=backend,
        machines={'checkout': _machine()},
        default_lock_wait_timeout_ms=30,
        lock_poll_interval_ms=5,
    )

    selected = await service.transition(
        machine_id='checkout',
        subject_id='order-2',
        event='selected',
        lock_lease_ms=5_000,
    )
    assert selected.status == TransitionStatus.APPLIED

    timeout = await service.transition(
        machine_id='checkout',
        subject_id='order-2',
        event='success',
        wait_for_unlock=True,
        lock_wait_timeout_ms=30,
        lock_poll_interval_ms=5,
    )
    assert timeout.status == TransitionStatus.LOCK_TIMEOUT

    await service.close()


@pytest.mark.asyncio
async def test_diskcache_backend_resets_state_on_service_restart(tmp_path) -> None:
    state_dir = tmp_path / 'state-reset'

    backend1 = DiskCacheStateBackend(str(state_dir))
    service1 = StateMachineService(backend=backend1, machines={'checkout': _machine()})
    selected = await service1.transition(
        machine_id='checkout',
        subject_id='order-3',
        event='selected',
    )
    assert selected.status == TransitionStatus.APPLIED
    await service1.close()

    backend2 = DiskCacheStateBackend(str(state_dir))
    service2 = StateMachineService(backend=backend2, machines={'checkout': _machine()})
    state = await service2.get_state('checkout', 'order-3', create_if_missing=False)
    assert state is None
    await service2.close()
