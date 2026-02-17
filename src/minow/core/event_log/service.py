from __future__ import annotations

# Compatibility shim. New code should import concrete implementations from
# dedicated modules (`buffered`, `diskcache`, `in_memory`, `protocol`).
from minow.core.event_log.buffered import BufferedEventLog
from minow.core.event_log.diskcache import DiskCacheEventLog
from minow.core.event_log.in_memory import InMemoryEventLog
from minow.core.event_log.protocol import EventLog

__all__ = [
    'BufferedEventLog',
    'DiskCacheEventLog',
    'EventLog',
    'InMemoryEventLog',
]
