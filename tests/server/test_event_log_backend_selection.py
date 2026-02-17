from __future__ import annotations

import minow.server.app as app_module
from minow.core.event_log import DiskCacheEventLog


def test_event_log_backend_falls_back_to_diskcache_when_valkey_unreachable(monkeypatch) -> None:
    monkeypatch.setenv('MINOW_EVENT_LOG_BACKEND', 'valkey')
    monkeypatch.setenv('MINOW_EVENT_LOG_VALKEY_FALLBACK_TO_DISKCACHE', 'true')
    monkeypatch.setattr(app_module, '_tcp_reachable', lambda **kwargs: False)

    backend, kind = app_module._build_event_log_backend()

    assert kind == 'diskcache'
    assert isinstance(backend, DiskCacheEventLog)


def test_event_log_backend_diskcache_explicit(monkeypatch) -> None:
    monkeypatch.setenv('MINOW_EVENT_LOG_BACKEND', 'diskcache')

    backend, kind = app_module._build_event_log_backend()

    assert kind == 'diskcache'
    assert isinstance(backend, DiskCacheEventLog)
