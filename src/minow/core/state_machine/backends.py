from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Protocol

try:
    from diskcache import Cache
except ModuleNotFoundError:  # pragma: no cover - environment-dependent optional import
    Cache = None  # type: ignore[assignment]


class StateBackend(Protocol):
    @contextmanager
    def transaction(self) -> Iterator[None]: ...

    def get(self, key: str) -> dict[str, Any] | None: ...

    def set(self, key: str, value: dict[str, Any]) -> None: ...

    def delete(self, key: str) -> bool: ...

    def close(self) -> None: ...


class DiskCacheStateBackend:
    def __init__(self, directory: str, *, reset_on_start: bool = True) -> None:
        if Cache is None:
            raise RuntimeError('diskcache is not installed; install dependency to use DiskCacheStateBackend')
        self._cache = Cache(directory)
        if reset_on_start:
            self._cache.clear()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._cache.transact():
            yield

    def get(self, key: str) -> dict[str, Any] | None:
        payload = self._cache.get(key, default=None)
        if payload is None:
            return None
        if not isinstance(payload, dict):
            raise TypeError(f'invalid state payload type for key={key!r}: {type(payload)!r}')
        return payload

    def set(self, key: str, value: dict[str, Any]) -> None:
        self._cache.set(key, value)

    def delete(self, key: str) -> bool:
        return bool(self._cache.delete(key))

    def close(self) -> None:
        self._cache.close()
