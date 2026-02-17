# Dataset-driven Enrichment Offload (RISC)

## 1. Проблема

`reduce_items`/`enrich_items` полезны для базовых кейсов, но быстро упираются в потолок:

- сложные merge-правила;
- зависимость от внешних источников;
- бизнес-логика обогащения по доменным правилам;
- сложные конфликты форматов (`list` vs `{items: [...]}` vs map-объекты).

Расширять эти мутаторы до "универсального ETL" в Minow — нарушение RISC.

## 2. Ключевая идея

Отключить `reduce_items`/`enrich_items` в core-runtime и вынести enrichment/reduction во внешний сервис.

Рекомендуемый паттерн:

1. По ключам в dataset определить, есть ли "интересные" объекты.
2. Если есть — отправить запрос в специальный upstream enrichment-сервис.
3. Если нет — идти обычным upstream.

Важно: для backend-to-backend вызова лучше `PROXY`, а не `REDIRECT`.
`REDIRECT` меняет поведение клиента и раскрывает внешние URL.

## 3. Почему это лучше

1. Соответствует RISC: Minow не превращается в вычислительный движок.
2. Сложная логика живет там, где ей место: в отдельном сервисе, который проще масштабировать и тестировать отдельно.
3. QA получает предсказуемый и прозрачный pipeline.
4. Мутатор остается маленьким и стабильным.

## 4. Минимальные изменения в поведении mutator-ов (рекомендация)

Не ломая текущий контракт, добавить семантику "decision output":

- `matched_keys_count`;
- `matched_keys_preview` (ограниченный список);
- `all_removed` (уже есть логически через `on_all_removed`).

Эти поля нужны оркестратору для ветвления, без усложнения самого мутатора.

Дополнительно можно ввести режимы для `reduce_items`:

- `remove_if_in_dataset` (текущий смысл);
- `keep_only_if_in_dataset` (для выделения поднабора в спец-upstream).

## 5. Два режима интеграции со спец-сервисом

## 5.1 Direct upstream (рекомендуемый default)

Minow отправляет обычный HTTP-запрос в enrichment-сервис как в любой upstream:

- тот же method/path/query/headers/body;
- дальше сервис сам решает, как обогащать и какой `HttpResponse` вернуть.

Плюсы:

- нулевой новый протокол;
- проще дебаг через curl/mitm;
- минимальный vendor lock.

## 5.2 Minow envelope mode (опционально)

Если нужен строгий typed-контракт, Minow может отправлять JSON-envelope.

Запрос:

```json
{
  "request": {
    "method": "POST",
    "path": "/api/orders/batch",
    "headers": {"content-type": ["application/json"]},
    "query_params": {"tenant": ["qa"]},
    "body": {"encoding": "base64", "value": "eyJpdGVtcyI6W119"}
  },
  "context": {
    "route_id": "orders_flow",
    "matched_keys_count": 2,
    "matched_keys_preview": ["1", "2"]
  }
}
```

Ответ:

```json
{
  "response": {
    "status_code": 200,
    "headers": {"content-type": ["application/json"]},
    "body": {"encoding": "base64", "value": "eyJpdGVtcyI6W3siaWQiOiIxIn1dfQ=="}
  }
}
```

`encoding`:

- `utf8` для текстов;
- `base64` для бинарных payload.

## 6. Предложенный execution pattern в правилах

1. `request_modify.json_ops.reduce_items` отфильтровывает/выделяет нужные объекты.
2. Если есть dataset-hit (или `all_removed=false` для выбранного режима), выполняется `PROXY` в enrichment upstream.
3. Иначе — следующий `PROXY` шаг в основной upstream.

Это оставляет цепочку прозрачной:
`request_match -> request_modify -> response_match -> response_modify`.

## 7. Риски и guardrails

1. Нужен лимит на размер `matched_keys_preview`.
2. Нужен timeout budget для enrichment upstream (rule-level override).
3. Нужен allowlist хостов (уже согласуется с `settings.egress_policy`).
4. При недоступности enrichment-сервиса — переход на следующий step, а не hard-fail по умолчанию (настраивается
   политикой).

## 8. Итоговая рекомендация

1. Не превращать `enrich_items`/`reduce_items` в "универсальный комбайн".
2. Держать в Minow только простой детерминированный data-plane.
3. Для сложного enrichment использовать внешний сервис через `PROXY`.
4. Envelope mode оставить опциональным для команд, которым нужен строгий typed integration contract.
