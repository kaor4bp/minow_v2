# MINOW: Фундаментальное разделение зон ответственности

## 1. Цель документа

Этот документ фиксирует **базовые, долгоживущие контракты** системы и не зависит от текущей версии rule-schema.

Документ отвечает на вопрос: **какой слой за что отвечает и чего он делать не должен**.

---

## 2. Базовые инварианты (не меняются)

1. **RISC-принцип**

- Разрешены только простые, детерминированные инструкции.
- Любая сложная логика (генерация, бизнес-вычисления) выносится за пределы Minow.

2. **Базовые типы HTTP-правил**

- `MOCK`: вернуть контролируемый ответ.
- `PROXY`: отправить запрос в upstream и вернуть ответ.
- `REDIRECT`: вернуть redirect-ответ клиенту.
- `LISTEN`: зафиксировать событие/трафик без изменения бизнес-логики ответа.

3. **Потоковая обработка как default**

- Тела request/response обрабатываются потоково.
- Spool хранит декомпрессированные байты как транспортно-нейтральный источник.

4. **Предсказуемость выше магии**

- Deterministic routing/execution.
- Явная деградация (`skip_step`/следующий action), а не скрытые эвристики.

---

## 3. Зоны ответственности

### 3.1 Rule Schema Layer

**Отвечает за:**

- декларативное описание того, что нужно сделать;
- валидацию структуры/типов конфигурации.

**Не отвечает за:**

- выполнение HTTP;
- хранение состояния;
- побочные эффекты.

---

### 3.2 Router

**Отвечает за:**

- первичное отсечение кандидатов по данным, доступным до чтения body;
- детерминированный порядок кандидатов;
- snapshot-консистентность набора правил на время запроса.

**Не отвечает за:**

- body-анализ;
- исполнение шагов/мутаторов;
- fallback-политику runtime.

---

### 3.3 Inbound DataPipeline

**Отвечает за:**

- потоковое чтение и декомпрессию request body;
- декодинг текста и запуск потоковых анализаторов/предикатов;
- spool (memory/file) как единый source-of-truth тела.

**Не отвечает за:**

- HTTP-семантику (headers/query/status code);
- выбор fallback стратегии между action-ами;
- state transitions.

---

### 3.4 HTTP Orchestrator

**Отвечает за:**

- end-to-end сценарий обработки HTTP-запроса;
- координацию Router + DataPipeline + встроенного Action Executor;
- запуск side-effects через background tasks;
- жизненный цикл spool (retain/delete policy).

**Не отвечает за:**

- низкоуровневый парсинг тела (делегирует DataPipeline);
- хранение состояния/данных (делегирует специализированным сервисам).

---

### 3.5 Action Executor (подсистема HTTP Orchestrator)

**Отвечает за:**

- исполнение `MOCK/PROXY/REDIRECT/LISTEN`;
- цепочку `request_match -> request_modify -> response_match -> response_modify`;
- переход к следующему action при `skip_step`.
- запуск body-мутаций через текущий Rust DataPipeline facade (request/response body path).
- применение protocol-мутаций (`headers/query/status`) средствами оркестратора.

**Не отвечает за:**

- compile/validation схемы;
- выбор кандидатов на router-уровне.

---

### 3.6 State Machine Service (`core.state_machine`)

**Отвечает за:**

- атомарное хранение и смену фаз состояния;
- CAS-подобные гарантии (`expected_phase`, `expected_revision`);
- deterministic transitions по событию.
- системный lock lifecycle для `on_selected` (acquire/wait/release/timeout).

**Не отвечает за:**

- интерпретацию HTTP-протокола;
- хранение больших payload;
- маршрутизацию правил.

**Backend policy:**

- текущая реализация: `diskcache` (атомарные транзакции);
- состояния сбрасываются при старте сервера (reset-on-start);
- будущая замена backend (например Mongo) не должна менять lock/transition контракт сервиса.

---

### 3.7 Dataset/Object Store Service

**Отвечает за:**

- CRUD mock-объектов;
- lookup для dataset-backed `MOCK` actions (enrichment/reduction делегируются во внешний сервис).

**Не отвечает за:**

- HTTP execution;
- state transitions.

---

### 3.8 Event/Observe Layer

**Отвечает за:**

- публикацию LISTEN-событий;
- доставку telemetry/audit событий.

**Не отвечает за:**

- принятие routing/execution решений.

---

## 4. Межслойные правила (строгие)

1. Router не читает body.
2. DataPipeline не знает про HTTP протокол.
3. StateMachine не знает про rules/actions/proxy.
4. Dataset store не знает про routing.
5. Orchestrator связывает слои, но не подменяет их ответственность.

---

## 5. Что относится к базовой документации

- RISC-принципы.
- Базовые rule capabilities (`MOCK/PROXY/REDIRECT/LISTEN`).
- Архитектурные контракты Router/Orchestrator/DataPipeline/StateMachine.

## 6. Что относится к текущей документации

- конкретный формат rule-schema v3;
- текущий набор полей/операторов;
- текущие ограничения реализации и gap-анализ.
