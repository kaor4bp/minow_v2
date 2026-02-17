from __future__ import annotations

from collections.abc import Iterator, MutableMapping
from threading import RLock
from typing import Protocol

DatasetPayload = dict[str, object]


class DatasetError(Exception):
    pass


class DatasetNotFoundError(DatasetError, KeyError):
    pass


class DatasetAlreadyExistsError(DatasetError):
    pass


class DatasetItemAlreadyExistsError(DatasetError):
    pass


class DatasetStorage(Protocol):
    async def create_dataset(self, dataset_id: str, payload: DatasetPayload | None = None) -> None: ...

    async def get_dataset(self, dataset_id: str) -> DatasetPayload | None: ...

    async def list_datasets(self) -> list[str]: ...

    async def upsert_dataset(self, dataset_id: str, payload: DatasetPayload) -> None: ...

    async def delete_dataset(self, dataset_id: str) -> bool: ...

    async def get_item(self, dataset_id: str, key: str) -> object | None: ...

    async def exists_item(self, dataset_id: str, key: str) -> bool: ...

    async def create_item(self, dataset_id: str, key: str, value: object) -> None: ...

    async def upsert_item(self, dataset_id: str, key: str, value: object) -> None: ...

    async def update_item_merge(self, dataset_id: str, key: str, patch: dict[str, object]) -> None: ...

    async def delete_item(self, dataset_id: str, key: str) -> bool: ...

    async def list_items(
        self,
        dataset_id: str,
        *,
        cursor: str | None = None,
        limit: int = 100,
    ) -> tuple[list[tuple[str, object]], str | None]: ...


class InMemoryDatasetStorage(MutableMapping[str, DatasetPayload]):
    """
    Thread-safe in-memory dataset storage.

    Provides both async storage API (for orchestrator/server) and mapping API
    (for tests/dev shortcuts).
    """

    def __init__(self, initial: dict[str, DatasetPayload] | None = None) -> None:
        self._lock = RLock()
        self._store: dict[str, DatasetPayload] = dict(initial or {})

    async def create_dataset(self, dataset_id: str, payload: DatasetPayload | None = None) -> None:
        with self._lock:
            if dataset_id in self._store:
                raise DatasetAlreadyExistsError(f'dataset already exists: {dataset_id}')
            self._store[dataset_id] = dict(payload or {})

    async def get_dataset(self, dataset_id: str) -> DatasetPayload | None:
        return self.get(dataset_id)

    async def list_datasets(self) -> list[str]:
        with self._lock:
            return sorted(self._store.keys())

    async def upsert_dataset(self, dataset_id: str, payload: DatasetPayload) -> None:
        self[dataset_id] = dict(payload)

    async def delete_dataset(self, dataset_id: str) -> bool:
        with self._lock:
            return self._store.pop(dataset_id, None) is not None

    async def get_item(self, dataset_id: str, key: str) -> object | None:
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            return dataset.get(key)

    async def exists_item(self, dataset_id: str, key: str) -> bool:
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            return key in dataset

    async def create_item(self, dataset_id: str, key: str, value: object) -> None:
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            if key in dataset:
                raise DatasetItemAlreadyExistsError(f'item already exists: dataset={dataset_id}, key={key}')
            dataset[key] = value

    async def upsert_item(self, dataset_id: str, key: str, value: object) -> None:
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            dataset[key] = value

    async def update_item_merge(self, dataset_id: str, key: str, patch: dict[str, object]) -> None:
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            current = dataset.get(key)
            if current is None:
                raise KeyError(f'item not found: dataset={dataset_id}, key={key}')
            if not isinstance(current, dict):
                raise TypeError('update_item_merge expects object value in storage')
            merged = dict(current)
            merged.update(patch)
            dataset[key] = merged

    async def delete_item(self, dataset_id: str, key: str) -> bool:
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            return dataset.pop(key, None) is not None

    async def list_items(
        self,
        dataset_id: str,
        *,
        cursor: str | None = None,
        limit: int = 100,
    ) -> tuple[list[tuple[str, object]], str | None]:
        if limit <= 0:
            raise ValueError('limit must be > 0')
        with self._lock:
            dataset = self._require_dataset_locked(dataset_id)
            items = sorted(dataset.items(), key=lambda pair: pair[0])

            start = 0
            if cursor is not None:
                for index, (item_key, _) in enumerate(items):
                    if item_key > cursor:
                        start = index
                        break
                else:
                    return [], None

            page = items[start : start + limit]
            if not page:
                return [], None
            next_cursor = page[-1][0] if start + limit < len(items) else None
            return page, next_cursor

    def __getitem__(self, key: str) -> DatasetPayload:
        with self._lock:
            return self._store[key]

    def __setitem__(self, key: str, value: DatasetPayload) -> None:
        with self._lock:
            self._store[key] = dict(value)

    def __delitem__(self, key: str) -> None:
        with self._lock:
            del self._store[key]

    def __iter__(self) -> Iterator[str]:
        with self._lock:
            return iter(list(self._store.keys()))

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)

    def _require_dataset_locked(self, dataset_id: str) -> DatasetPayload:
        dataset = self._store.get(dataset_id)
        if dataset is None:
            raise DatasetNotFoundError(f'dataset not found: {dataset_id}')
        return dataset
