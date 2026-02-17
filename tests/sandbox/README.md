# JSON Sandbox Scenarios

`tests/sandbox/test_json_scenarios.py` runs scenario files from `tests/sandbox/scenarios/*.json`.

Each scenario is executed as:

1. Create app (`create_app()`).
2. Seed mock responses via `PUT /minow/admin/mock-responses/{response_id}`.
3. Load rules via `POST /minow/admin/rules/replace?version=...`.
4. Send requests to `"/route" + request.path`.
5. Assert responses.
6. Optionally assert LISTEN events via `GET /minow/admin/listen-events`.
7. Cleanup retained spool files from LISTEN events.

## Minimal schema

```json
{
  "name": "scenario name",
  "rules_version": 1,
  "rules": [],
  "mock_responses": [
    {
      "response_id": "resp_1",
      "status_code": 200,
      "content_type": "application/json",
      "body_json": {"ok": true}
    }
  ],
  "requests": [
    {
      "name": "step 1",
      "request": {
        "method": "POST",
        "path": "/api/test",
        "headers": {"content-type": "application/json"},
        "query": {"q": "x"},
        "body_json": {"x": 1}
      },
      "expect": {
        "status_code": 200,
        "headers": {"location": "https://example.org"},
        "headers_contains": {"content-type": "application/json"},
        "body_json": {"ok": true}
      }
    }
  ],
  "listen_expect": {
    "min_count": 1,
    "events": [
      {
        "path": "/api/test",
        "method": "POST",
        "body_size": 10,
        "has_spool_file": true,
        "body_preview_contains": "ok"
      }
    ]
  }
}
```

## Body fields (mutually exclusive)

- `body_text`: UTF-8 text payload.
- `body_json`: JSON payload (compact encoding).
- `body_base64`: binary payload in base64.

Same rule applies to `mock_responses[*]`, `requests[*].request`, and `requests[*].expect`.
