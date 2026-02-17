# MINOW HTTP Orchestrator Spec (текущий контракт)

## 1. Назначение

`HttpDataOrchestratorV2` — control-plane HTTP запроса.

Он отвечает за:

- запуск inbound body pipeline;
- выбор route по результатам routing + inbound matching;
- исполнение action-цепочки через встроенный `HttpActionExecutorV2`;
- управление lifecycle spool (retain/delete);
- логирование событий запроса в `core.event_log`.

## 2. Контракт с DataPipeline

Оркестратор передает в inbound pipeline:

- body stream;
- inbound candidates;
- control policy (`FinalizeInboundControl`);
- `content-encoding`/`content-type`.

Оркестратор получает из pipeline:

- `InboundDataPipelineResult`;
- `SpoolResult`;
- выбранный список matched rule ids.

Оркестратор не подменяет semantics результата pipeline.

## 3. Контракт с Action Executor

Action executor (внутренняя подсистема оркестратора) исполняет:

- `MOCK`;
- `PROXY`;
- `REDIRECT`;
- обработку `on_timeout/on_tls_error/on_network_error/on_disconnect`.

Также executor:

- применяет request/response mutators;
- делает upstream запросы;
- формирует финальный `Response`.

## 4. LISTEN semantics

LISTEN определяется отдельными `listen_taps`.

При совпадении tap:

- фиксируется listen event;
- сам tap не переопределяет route/action chain;
- spool retention для LISTEN контролируется оркестратором.

## 5. Фактический request lifecycle

Минимальная последовательность:

1. `request.received`
2. inbound resolve
3. `routing.completed`
4. (опционально) `route.selected`
5. execution через action executor
6. `request.completed` или `request.execution_failed`

## 6. Event names (текущий фактический набор)

На уровне оркестратора/экзекьютора используются события вида:

- `request.*`
- `routing.*`
- `route.*`
- `action.*`
- `upstream.*`
- `response.*`
- `proxy.*`
- `system.*`
- `listen.*`

Полный список должен считаться implementation detail; гарантируется только стабильность семантики групп (
`request/route/action/upstream/...`), а не полный неизменный перечень строк.

## 7. Side-effect boundaries

1. Upstream send выполняется только после выбора action.
2. Cleanup spool всегда выполняется оркестратором (с учетом retention policy).
3. State-machine transitions запускаются через `StateMachineService` и не смешиваются с transport parsing.
