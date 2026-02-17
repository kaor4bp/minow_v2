# MINOW DataPipeline Spec (текущий контракт)

## 1. Scope

Этот документ описывает **текущий реализованный** контракт `DataPipeline` в проекте.

Важно:

- runtime использует только Rust dataplane для body-предикатов/мутаций;
- Python-слой выполняет orchestration и контроль;
- здесь нет описания целевой/будущей архитектуры, только фактическое поведение.

## 2. Роль DataPipeline

`DataPipeline` отвечает за body-dataflow:

- потоковое чтение входного тела;
- декомпрессию/декодинг/JSON matching в Rust;
- формирование spool (memory/file);
- возврат результатов матчинга кандидатов.

`DataPipeline` не отвечает за:

- HTTP semantics (`headers/query/status/url`);
- выбор action-цепочки;
- storage side-effects (LISTEN/datasets/state updates);
- protocol fallback/retry policy.

## 3. Inbound pipeline (фактический API)

Вход (`InboundDataPipeline`):

- `source: AsyncIterable[bytes]`;
- `candidates: list[InboundCandidate]`;
- `control_client` (checkpoint decision);
- `content_encoding`, `content_type`;
- `InboundDataPipelineConfig`.

Выход (`InboundDataPipelineResult`):

- `outcome: SUCCESS | NO_MATCH | FAILED`;
- `matched_rule_ids`, `rejected_rule_ids`, `hard_failed_rule_ids`;
- `spool: SpoolResult`;
- `parse_error`/`failure_reason`;
- `job_timings_ms` (опционально).

## 4. Control contract

Поддерживаемые директивы (`ControlDirective`):

- `CONTINUE_SCAN`;
- `FINALIZE_MATCH_SET`;
- `ABORT`.

Фактически используемый checkpoint в inbound-пайплайне:

- `INBOUND_MATCH_SNAPSHOT`.

`BEFORE_TRANSFER` существует в типах control API, но текущим inbound runtime не используется.

## 5. Matcher/Mutator engine policy

Body DSL (например `kind=json + JSONPointer + JsonLogic`) исполняется только Rust dataplane.

Python-слой не делает:

- re-interpretation DSL;
- скрытые fallback engine-ветки;
- дополнительную бизнес-логику поверх результатов Rust.

## 6. Spool contract

`SpoolResult` — единый источник тела после inbound-обработки:

- `in_memory` либо `file_path`;
- `total_bytes` всегда указывается.

Политика retention/delete определяется оркестратором, не DataPipeline.

## 7. Event model (фактический статус)

DataPipeline не публикует отдельный стабильный публичный каталог event-code в API.
Наблюдаемость запроса реализуется на уровне HTTP оркестратора и `core.event_log`.

Поэтому event-code в этой спецификации не фиксируются как отдельный совместимый контракт DataPipeline.

## 8. Non-goals

1. Обработка transport metadata внутри DataPipeline.
2. Исполнение HTTP actions внутри DataPipeline.
3. Storage/protocol side-effects внутри DataPipeline.
4. Script hooks/runtime code execution.
