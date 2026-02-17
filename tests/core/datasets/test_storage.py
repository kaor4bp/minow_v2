from __future__ import annotations

import pytest

from minow.core.datasets import (
    DatasetAlreadyExistsError,
    DatasetItemAlreadyExistsError,
    DatasetNotFoundError,
    InMemoryDatasetStorage,
)


@pytest.mark.asyncio
async def test_in_memory_dataset_storage_async_contract() -> None:
    storage = InMemoryDatasetStorage()

    await storage.upsert_dataset('orders', {'1': {'id': '1'}})
    payload = await storage.get_dataset('orders')
    assert payload == {'1': {'id': '1'}}

    deleted = await storage.delete_dataset('orders')
    assert deleted is True
    assert await storage.get_dataset('orders') is None

    deleted_missing = await storage.delete_dataset('orders')
    assert deleted_missing is False


@pytest.mark.asyncio
async def test_create_dataset_fails_when_dataset_already_exists() -> None:
    storage = InMemoryDatasetStorage()
    await storage.create_dataset('orders')

    with pytest.raises(DatasetAlreadyExistsError):
        await storage.create_dataset('orders')


@pytest.mark.asyncio
async def test_dataset_item_crud_operations() -> None:
    storage = InMemoryDatasetStorage()
    await storage.create_dataset('orders')

    assert await storage.exists_item('orders', '1') is False
    assert await storage.get_item('orders', '1') is None

    await storage.create_item('orders', '1', {'id': '1', 'status': 'NEW'})
    assert await storage.exists_item('orders', '1') is True
    assert await storage.get_item('orders', '1') == {'id': '1', 'status': 'NEW'}

    with pytest.raises(DatasetItemAlreadyExistsError):
        await storage.create_item('orders', '1', {'id': '1'})

    await storage.update_item_merge('orders', '1', {'status': 'UPDATED', 'retry': 1})
    assert await storage.get_item('orders', '1') == {'id': '1', 'status': 'UPDATED', 'retry': 1}

    await storage.upsert_item('orders', '2', {'id': '2'})
    assert await storage.get_item('orders', '2') == {'id': '2'}

    deleted = await storage.delete_item('orders', '2')
    assert deleted is True
    assert await storage.get_item('orders', '2') is None

    deleted_again = await storage.delete_item('orders', '2')
    assert deleted_again is False


@pytest.mark.asyncio
async def test_dataset_item_operations_fail_for_missing_dataset() -> None:
    storage = InMemoryDatasetStorage()

    with pytest.raises(DatasetNotFoundError):
        await storage.get_item('missing', '1')
    with pytest.raises(DatasetNotFoundError):
        await storage.exists_item('missing', '1')
    with pytest.raises(DatasetNotFoundError):
        await storage.create_item('missing', '1', {'x': 1})
    with pytest.raises(DatasetNotFoundError):
        await storage.upsert_item('missing', '1', {'x': 1})
    with pytest.raises(DatasetNotFoundError):
        await storage.update_item_merge('missing', '1', {'x': 2})
    with pytest.raises(DatasetNotFoundError):
        await storage.delete_item('missing', '1')


@pytest.mark.asyncio
async def test_update_item_merge_requires_existing_object_value() -> None:
    storage = InMemoryDatasetStorage()
    await storage.create_dataset('orders', {'1': 'raw'})

    with pytest.raises(TypeError):
        await storage.update_item_merge('orders', '1', {'status': 'x'})
    with pytest.raises(KeyError):
        await storage.update_item_merge('orders', '404', {'status': 'x'})


@pytest.mark.asyncio
async def test_list_datasets_and_list_items_pagination() -> None:
    storage = InMemoryDatasetStorage()
    await storage.create_dataset('z')
    await storage.create_dataset('a')
    await storage.create_dataset('m')

    assert await storage.list_datasets() == ['a', 'm', 'z']

    await storage.upsert_dataset(
        'a',
        {
            'b': {'id': 'b'},
            'a': {'id': 'a'},
            'c': {'id': 'c'},
        },
    )

    page1, cursor1 = await storage.list_items('a', limit=2)
    assert page1 == [('a', {'id': 'a'}), ('b', {'id': 'b'})]
    assert cursor1 == 'b'

    page2, cursor2 = await storage.list_items('a', cursor=cursor1, limit=2)
    assert page2 == [('c', {'id': 'c'})]
    assert cursor2 is None

    page3, cursor3 = await storage.list_items('a', cursor='z', limit=2)
    assert page3 == []
    assert cursor3 is None

    with pytest.raises(ValueError):
        await storage.list_items('a', limit=0)


def test_in_memory_dataset_storage_mapping_compatibility() -> None:
    storage = InMemoryDatasetStorage()
    storage['orders'] = {'1': {'id': '1'}}

    assert storage.get('orders') == {'1': {'id': '1'}}
    assert len(storage) == 1
    assert list(storage) == ['orders']
