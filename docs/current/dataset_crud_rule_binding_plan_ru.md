# План: Dataset CRUD + привязка к Response Action

## 1. Цель

Сделать `Dataset` полноценной подсистемой для двух задач:

1. Admin CRUD над наборами и item.
2. Runtime lookup в `MOCK` response action (дополнительные данные для формирования ответа).

Ограничение по RISC: только простые операции по ключу. Без runtime-скриптов, без сложного query DSL.

## 2. Scope (MVP)

В MVP поддерживаем:

1. `Dataset` как key-value store (`key: str`, `value: JSON object`).
2. Admin CRUD:
    - create/get/delete dataset;
    - create/upsert/get/delete/list item.
3. Runtime интеграцию только через `dataset` в `MOCK` action:
    - `dataset.id`
    - `dataset.key`
    - `dataset.on_not_exists` (`skip_step|fail_step`)
4. Подстановки dataset-значений в `response` шаблоны (`"{dataset.*}"`).

## 3. Anti-scope (не делаем сейчас)

1. Runtime condition/effect блоки для dataset внутри action.
2. Runtime CRUD-операции из rule/action.
3. Транзакции на несколько ключей.
4. Сложные фильтры по значению (`where`, SQL-like).

## 4. Контракт storage слоя

Минимальный интерфейс:

1. Dataset-level:
    - `create_dataset(dataset_id)`
    - `get_dataset(dataset_id)`
    - `delete_dataset(dataset_id)`
    - `list_datasets()`
2. Item-level:
    - `get_item(dataset_id, key)`
    - `exists_item(dataset_id, key)`
    - `create_item(dataset_id, key, value)`
    - `upsert_item(dataset_id, key, value)`
    - `delete_item(dataset_id, key)`
    - `list_items(dataset_id, cursor, limit)`

Семантика:

1. `create_item` падает при существующем ключе.
2. `upsert_item` всегда успешен.
3. Все операции deterministic, по одному ключу.

## 5. HTTP API (admin)

## 5.1 Dataset endpoints

1. `PUT /minow/admin/datasets/{dataset_id}`
2. `GET /minow/admin/datasets/{dataset_id}`
3. `DELETE /minow/admin/datasets/{dataset_id}`
4. `GET /minow/admin/datasets`

## 5.2 Item endpoints

1. `PUT /minow/admin/datasets/{dataset_id}/items/{key}` - upsert.
2. `POST /minow/admin/datasets/{dataset_id}/items/{key}` - create only.
3. `GET /minow/admin/datasets/{dataset_id}/items/{key}`.
4. `DELETE /minow/admin/datasets/{dataset_id}/items/{key}`.
5. `HEAD /minow/admin/datasets/{dataset_id}/items/{key}` - exists check.
6. `GET /minow/admin/datasets/{dataset_id}/items?cursor=...&limit=...`.

## 6. Runtime-контракт `MOCK` action

Пример:

```yaml
- id: mock_from_dataset
  do: MOCK
  dataset:
    id: http_responses
    key:
      tenant: "{tenant}"
      order_id: "{order_id}"
      variant: "fallback"
    on_not_exists: skip_step
  response:
    status_code: 200
    headers: "{dataset.headers}"
    json: "{dataset.json}"
```

Правила:

1. `response` всегда определяет финальный ответ.
2. `dataset` только дополняет контекст значениями из storage.
3. При отсутствии dataset item:
    - `skip_step` -> перейти к следующему step;
    - `fail_step` -> ошибка step.

Итератор для массива lookup-результатов:

1. `"{dataset[*].json}"` — это iterator.
2. Он разворачивается в список вида `[dataset[0].json, dataset[1].json, ...]`.

## 7. Runtime поведение оркестратора (MVP)

Порядок:

1. Выбрать `MOCK` step.
2. Если задан `dataset`: выполнить lookup.
3. Если lookup пустой: применить `on_not_exists`.
4. Если lookup успешный: заполнить `dataset`-контекст и отрендерить `response` шаблоны.
5. Вернуть сформированный ответ.

## 8. Политики ошибок

1. Ошибка dataset lookup -> `fail_step`.
2. Ошибка рендеринга шаблона dataset -> `fail_step`.
3. Если требуется более мягкое поведение, использовать `on_not_exists: skip_step` и следующий fallback step.

## 9. Безопасность и guardrails

1. Ограничить размер item (`max_dataset_item_bytes`).
2. Ограничить длину ключа.
3. Ограничить `list_items.limit`.
4. Логировать dataset lookup ошибки в event stream.

## 10. Этапы реализации

1. Storage фундамент (`InMemory` + unit tests).
2. Admin CRUD endpoints + API tests.
3. Runtime lookup в `MOCK` + template substitution.
4. Нагрузочные проверки чтения dataset при fallback-цепочках.

## 11. Ключевая архитектурная рекомендация

Если в сценарии нужна сложная логика обогащения/агрегации:

1. вынести в внешний сервис;
2. вызывать его через `PROXY`;
3. `Dataset` в Minow использовать как простой deterministic слой хранения мок-объектов.
