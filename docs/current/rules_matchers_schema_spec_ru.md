# MINOW Rules & Matchers Schema v3 (RISC)

## 1. Цель схемы

Схема определяет декларативные HTTP-правила Minow для QA-ориентированного мокинга/проксирования так, чтобы:

- правила были короткими и читаемыми;
- поведение было детерминированным;
- сложность оставалась вне runtime (RISC).

Ключевая идея: переиспользуемые сущности можно выносить в каталоги, но в любом месте допускается inline-описание.

---

## 2. Принципы

1. **RISC**: только простые декларативные инструкции.
2. **Rules-first readability**: в route остаются только `match` + `actions`.
3. **Переиспользование без магии**: `actions_catalog`, `mutators`, `datasets`, `state_machines`.
4. **Детерминированность**: порядок действий всегда явный.
5. **No runtime code execution**.

---

## 3. Top-level сущности

```yaml
schema_version: 3

settings: {}            # глобальные defaults/guardrails

datasets: {}            # local mock object stores
state_machines: {}      # сценарии и переходы
mutators: {}            # переиспользуемые request/response mutator blocks
actions_catalog: {}     # переиспользуемые actions
routes: []              # request matcher -> ordered actions
listen_taps: []         # отдельные LISTEN-правила
```

Top-level блоки опциональны:

- `actions_catalog|mutators|datasets|state_machines` можно держать глобально и ссылаться по id;
- те же сущности можно задавать inline в конкретном action.

---

## 4. Matchers (compact)

```yaml
match:
  method: [GET, POST]         # string | list | null
  path: "^~ /api/orders/"    # nginx-style string
  headers:                     # list-matcher или strict map
    - { key: x-tenant, eq: qa, bind: tenant }
  query:
    - { key: attempt, gte: 2, bind: attempt }
  body:
    allow_materialization: true
    mode: all
    predicates:
      - kind: json
        path_engine: JSONPointer
        path: /order/id
        rule_engine: JsonLogic
        rule: { "==": [ { "var": "@" }, 42 ] }
```

Поддержка body-предикатов: `json` и рекурсивные группы `mode: all|any`.
Флаг `allow_materialization` обязателен и определяет, можно ли материализовывать body для этого matcher.

### 4.1 Политика engine для body matchers/mutators

Формат предикатов/мутаторов для body является **контрактом с Rust DataPipeline**.
Minow (Python-часть) не добавляет поверх этого контракта дополнительную бизнес-логику:

- оркестратор передает спецификации как данные;
- исполнение и валидация поддерживаемости выполняются в Rust dataplane;
- Python выступает только как orchestration/control-plane.

Базовый формат предиката:

```json
{
  "kind": "json",
  "path_engine": "JSONPointer",
  "path": "/items/0/value",
  "rule_engine": "JsonLogic",
  "rule": { "and": [ {">=": [ {"var":"@"}, 5 ]}, {"<=": [ {"var":"@"}, 10 ]} ] }
}
```

Важно: если predicate/mutator не поддерживается Rust-движком или требует materialize при `allow_materialization: false`,
это считается ошибкой конфигурации/исполнения, а не поводом для Python-fallback логики.

Для `headers` и `query` доступен compact strict-map синтаксис:

```yaml
match:
  headers:
    x-tenant: qa
    x-scope: [read, write]
  query:
    tenant: qa
    ids: ["1", "2", "3"]
```

Этот синтаксис эквивалентен `exact`-матчерам.

---

## 5. Переменные и cast (до actions)

`route.variables` применяется после `match`/`bind` и до первого action.

```yaml
variables:
  - var: product_ids
    cast: list
    separator: ","
    item_cast: string
    on_error: use_default
    default: []
```

---

## 6. State machine (отдельная сущность)

```yaml
state_machines:
  checkout:
    initial: STARTED
    lock:
      wait_timeout_ms: 1200
      lease_ms: 5000
      poll_interval_ms: 25
    phases:
      STARTED:
        on:
          selected: UPSTREAM_IN_FLIGHT
          success: PAYMENT_DRAFT_CREATED
          response_mismatch: RETRY_ALLOWED
          timeout: UPSTREAM_TIMEOUT
          tls_error: TLS_ERROR
          network_error: UPSTREAM_ERROR
          failure: UPSTREAM_FAILED
      RETRY_ALLOWED:
        on:
          selected: UPSTREAM_RETRY_IN_FLIGHT
          success: PAYMENT_DRAFT_CREATED
          timeout: RETRY_EXHAUSTED
          failure: RETRY_FAILED
```

Action задает:

- `machine`
- `allow_phases`
- optional `lock` override
- optional `phase_overrides`

---

## 7. Datasets и lookup

```yaml
datasets:
  http_responses:
    key_field: composite
    value_kind: http_response
```

`MOCK` action может подключать dataset:

```yaml
dataset:
  source: http_responses                  # string id | inline DatasetSpec
  result_shape: flat                      # flat | grouped (default: flat)
  lookup:
    mode: one                             # one | many
    key:                                  # для mode=one
      tenant: "{tenant}"
      order_id: "{order_id}"
      variant: "fallback"
    on_not_exists: skip_step              # skip_step | fail_step
    not_found_scope: all                  # all | any (default: all)
    allow_many_per_key: false             # default: false
```

Bulk lookup:

```yaml
dataset:
  source: http_responses
  lookup:
    mode: many
    keys:
      - { tenant: "{tenant}", order_id: "{order_id_1}", variant: "fallback" }
      - { tenant: "{tenant}", order_id: "{order_id_2}", variant: "fallback" }
    on_not_exists: skip_step
    not_found_scope: all
    allow_many_per_key: true
```

Семантика `on_not_exists`:

- при `not_found_scope: all` (default) политика применяется, если не найден ни один ключ;
- при `not_found_scope: any` политика применяется, если отсутствует хотя бы один из ключей.

`allow_many_per_key`:

- `false`: на каждый ключ ожидается не более одного объекта;
- `true`: на ключ допускается несколько объектов.

Итератор dataset-значений:

- `"{dataset[*].json}"` — iterator;
- разворачивается в список: `[dataset[0].json, dataset[1].json, ...]`;
- порядок соответствует порядку lookup-ключей;
- финальная форма результата регулируется `dataset.result_shape` (`flat` по умолчанию).

---

## 8. Actions и Actions Catalog

### 8.1 Общая идея

Route содержит упорядоченный список `actions`.

Каждый элемент `actions` имеет тип:

- `string` -> ссылка на `actions_catalog.<id>`;
- `object` -> inline action.

```yaml
routes:
  - id: flow_orders
    match: { method: POST, path: "^~ /api/orders/" }
    actions:
      - proxy_primary
      - id: mock_inline_last
        do: MOCK
        response:
          status_code: 200
          body: { fallback: true }
```

### 8.2 Action types

Поддерживаются:

- `PROXY`
- `MOCK`
- `REDIRECT`

`LISTEN` вынесен в отдельный блок `listen_taps`.

### 8.3 Action id и события

`action.id` — опционален, но если задан, должен быть уникален в пределах контейнера:

- внутри одного route (`route.actions`);
- внутри одного `actions_catalog` item set.

Для event-переходов можно ссылаться на action по id:

```yaml
on_timeout:
  on_event: mock_timeout
```

Handler может быть:

- `on_event: <action_id>`
- или inline action-объект (`do: MOCK|REDIRECT|PROXY ...`).

Системные action-id (добавляются мигратором, если не заданы явно):

- `system-timeout-error`
- `system-tls-error`
- `system-all-routes-failed`
- `system-no-route`

Для `PROXY` без явных `on_timeout/on_tls_error` мигратор автоматически ставит ссылки:
`on_timeout: { on_event: system-timeout-error }`,
`on_tls_error: { on_event: system-tls-error }`.

---

## 9. Action-поля (compact)

### 9.1 PROXY

`request_match` на уровне action не используется.
Входной request matching задается только в `route.match`.

```yaml
do: PROXY
id: proxy_primary
request_modify: req_proxy_orders          # string id | inline mutator
response_match: { ... }                   # optional
response_modify: resp_proxy_orders        # string id | inline mutator
state: { ... }                            # optional
on_timeout: { on_event: mock_timeout }    # optional
on_tls_error: { on_event: mock_tls }      # optional
```

### 9.2 MOCK

```yaml
do: MOCK
id: mock_dataset
dataset:                                  # optional
  source: http_responses
  lookup: { ... }
response:
  status_code: 200
  headers: "{dataset.headers}"
  json: "{dataset.json}"
response_modify: resp_orders              # optional
state: { ... }                            # optional
```

`MOCK` всегда формирует финальный ответ через `response`.
`dataset` (если указан) добавляет данные для шаблонных подстановок.

### 9.3 REDIRECT

```yaml
do: REDIRECT
status_code: 307
url: "https://new.example.internal/v2/users/{user_id}"
```

---

## 10. Мутаторы

Mutator подключается как id или inline-объект.

```yaml
request_modify: req_proxy_orders

response_modify:
  set_headers:
    x-source: proxy
```

Граница исполнения модификаций:

- body-часть выполняется через DataPipeline (streaming path);
- `headers/query/status` применяются HTTP-оркестратором.

Null-семантика mutators зафиксирована отдельно:

- `/Users/kaor4bp/PycharmProjects/minow_v2/docs/current/mutator_null_semantics_ru.md`
- базовое правило: `null` запрещен, кроме явного случая `request_modify.set_target.port: null` (сброс явного порта).

---

## 11. Порядок выполнения actions

Внутри route действия идут строго сверху вниз.

- при `skip_step` или mismatch -> переход к следующему action;
- при первом успешном action -> выполнение route завершается;
- если все actions исчерпаны без успеха -> route считается неуспешным.

---

## 12. Routes и Listen taps

```yaml
routes:
  - id: flow_orders
    match:
      method: [GET, POST]
      path: "^~ /api/orders/"
      headers:
        - { key: x-tenant, eq: qa, bind: tenant }
      query:
        - { key: product_ids, exists: true, bind: product_ids }
      body:
        allow_materialization: true
        mode: all
        predicates:
          - kind: json
            path_engine: JSONPointer
            path: /order/id
            rule_engine: JsonLogic
            rule: { "==": [ { "var": "@" }, 42 ] }
    variables:
      - var: product_ids
        cast: list
        separator: ","
        item_cast: string
        on_error: use_default
        default: []
    actions:
      - proxy_primary
      - mock_dataset_fallback
      - mock_inline_last

listen_taps:
  - id: listen_orders
    match:
      method: POST
      path: "^~ /api/orders/"
    capture:
      request_body: true
      response_body: false
```

---

## 13. Guardrails

```yaml
settings:
  routing:
    tiebreak: route_rank_then_priority_then_rule_order
  budget_defaults:
    max_body_bytes: 10485760
    max_spool_bytes: 52428800
    max_action_time_ms: 3000
    max_rule_time_ms: 10000
    max_store_lookup_keys: 10000
  egress_policy:
    allowed_hosts: ["orders.primary.internal", "new.example.internal"]
    allowed_schemes: ["https"]
  state_lock_defaults:
    wait_timeout_ms: 1500
    lease_ms: 5000
    poll_interval_ms: 25
  dataset_lookup_defaults:
    not_found_scope: all
```

---

## 14. Каноничные примеры

- JSON: `/Users/kaor4bp/PycharmProjects/minow_v2/docs/current/examples/rules_schema_v3_example.json`
- YAML: `/Users/kaor4bp/PycharmProjects/minow_v2/docs/current/examples/rules_schema_v3_example.yaml`
- Route JSON samples (10): `/Users/kaor4bp/PycharmProjects/minow_v2/docs/current/examples/rules_route_examples_v3.json`
