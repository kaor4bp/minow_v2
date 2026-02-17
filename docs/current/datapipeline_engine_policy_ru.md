# Политика DataPipeline Engine (текущая)

## 1. Scope

Эта политика фиксирует текущий runtime-контракт для body matchers/mutators:

- единственный execution engine: **Rust DataPipeline**;
- Python-часть Minow: только orchestration/control-plane.

## 2. Контракт предиката

Базовый формат:

```json
{
  "kind": "json",
  "path_engine": "JSONPointer",
  "path": "/items/0/value",
  "rule_engine": "JsonLogic",
  "rule": {
    "and": [
      {
        ">=": [
          {
            "var": "@"
          },
          5
        ]
      },
      {
        "<=": [
          {
            "var": "@"
          },
          10
        ]
      }
    ]
  }
}
```

## 3. Что запрещено Python-слою

- исполнять body predicate/mutator самостоятельно;
- дополнять DSL скрытыми преобразованиями;
- делать fallback на альтернативный engine.

## 4. Ошибки и совместимость

Если Rust dataplane возвращает `unsupported`/`invalid`/`materialization_required`, это обрабатывается как штатная ошибка
конфигурации или исполнения.

Поведение должно быть прозрачным:

- причина ошибки возвращается наверх;
- оркестратор принимает решение по rule flow;
- семантика predicate/mutator не меняется между запусками.
