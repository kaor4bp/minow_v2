from __future__ import annotations

import asyncio

from minow.core.http.routing.models import RuleSnapshot
from minow.core.http.schemas.routes.document import HttpRouteSpec, HttpSchemaSpec


class RuleStorage:
    """Shared immutable schema snapshot storage."""

    def __init__(self) -> None:
        empty_schema = HttpSchemaSpec()
        self._snapshot = RuleSnapshot(version=0, rules_schema=empty_schema)
        self._lock = asyncio.Lock()

    async def replace_schema(self, schema: HttpSchemaSpec, *, version: int) -> RuleSnapshot:
        snapshot = RuleSnapshot(version=version, rules_schema=schema)
        async with self._lock:
            self._snapshot = snapshot
        return snapshot

    async def append_route(self, route: HttpRouteSpec) -> RuleSnapshot:
        async with self._lock:
            next_version = self._snapshot.version + 1
            routes = list(self._snapshot.rules_schema.routes)
            routes.append(route)
            schema = self._snapshot.rules_schema.model_copy(update={'routes': routes})
            snapshot = RuleSnapshot(version=next_version, rules_schema=schema)
            self._snapshot = snapshot
            return snapshot

    async def get_snapshot(self) -> RuleSnapshot:
        async with self._lock:
            return self._snapshot
