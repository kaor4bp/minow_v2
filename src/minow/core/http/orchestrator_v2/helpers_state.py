from __future__ import annotations

from uuid import uuid4

from minow.core.http.orchestrator_v2.models import ActionFailSignal, StateLockTicket
from minow.core.http.schemas.interaction import HttpRequest
from minow.core.http.schemas.routes.actions import ActionSpec
from minow.core.http.schemas.routes.document import HttpRouteSpec
from minow.core.state_machine import StateMachineService, TransitionStatus


def default_state_lock_subject(route: HttpRouteSpec, request: HttpRequest) -> str:
    _ = route
    return f'{request.method.value}:{request.path}'


async def acquire_state_lock(
    *,
    action: ActionSpec,
    action_context_id: str,
    route: HttpRouteSpec,
    request: HttpRequest,
    service: StateMachineService | None,
    subject_resolver,
    inline_machine_ids: dict[int, str],
) -> StateLockTicket | None:
    selector = getattr(action, 'state', None)
    if selector is None:
        return None

    if service is None:
        raise ActionFailSignal('state selector configured but state machine service is not configured')

    machine = selector.machine
    if isinstance(machine, str):
        machine_id = machine
    else:
        key = id(machine)
        machine_id = inline_machine_ids.get(key)
        if machine_id is None:
            machine_id = f'inline::{route.id}::{action_context_id}::{uuid4()}'
            service.register_machine(machine_id, machine)
            inline_machine_ids[key] = machine_id

    subject_id = subject_resolver(route, request)

    state = await service.get_state(
        machine_id,
        subject_id,
        create_if_missing=True,
        wait_for_unlock=True,
        lock_wait_timeout_ms=selector.lock.wait_timeout_ms if selector.lock else None,
        lock_poll_interval_ms=selector.lock.poll_interval_ms if selector.lock else None,
    )
    if state is None:
        raise ActionFailSignal(f'state machine not found: {machine_id}')

    if selector.allow_phases and state.phase not in selector.allow_phases:
        return None

    lock_owner = f'orchestrator:{uuid4()}'
    transition = await service.transition(
        machine_id=machine_id,
        subject_id=subject_id,
        event='selected',
        lock_owner=lock_owner,
        lock_wait_timeout_ms=selector.lock.wait_timeout_ms if selector.lock else None,
        lock_poll_interval_ms=selector.lock.poll_interval_ms if selector.lock else None,
        lock_lease_ms=selector.lock.lease_ms if selector.lock else None,
    )
    if transition.status != TransitionStatus.APPLIED:
        return None

    return StateLockTicket(
        machine_id=machine_id,
        subject_id=subject_id,
        lock_owner=lock_owner,
        selector=selector,
    )


async def transition_state(
    *,
    action: ActionSpec,
    ticket: StateLockTicket | None,
    event: str,
    service: StateMachineService | None,
) -> None:
    _ = action
    if ticket is None or service is None:
        return

    selector = ticket.selector
    if hasattr(selector, 'phase_overrides') and selector.phase_overrides:
        state = await service.get_state(
            ticket.machine_id,
            ticket.subject_id,
            create_if_missing=True,
            wait_for_unlock=True,
            lock_owner=ticket.lock_owner,
        )
        if state is not None:
            overrides = selector.phase_overrides.get(state.phase, {})
            target = overrides.get(event)
            if target:
                await service.set_phase(
                    machine_id=ticket.machine_id,
                    subject_id=ticket.subject_id,
                    phase=target,
                    lock_owner=ticket.lock_owner,
                    wait_for_unlock=True,
                )
                return

    await service.transition(
        machine_id=ticket.machine_id,
        subject_id=ticket.subject_id,
        event=event,
        lock_owner=ticket.lock_owner,
        wait_for_unlock=True,
        auto_lock_on_selected=False,
    )


async def release_state_lock(*, ticket: StateLockTicket | None, service: StateMachineService | None) -> None:
    if ticket is None or service is None:
        return
    await service.release_lock(
        machine_id=ticket.machine_id,
        subject_id=ticket.subject_id,
        lock_owner=ticket.lock_owner,
        force=False,
    )
