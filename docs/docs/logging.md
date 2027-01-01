# Logging

The service writes its logs to standard output, where they are collected by the container runtime. In the DataGEMS cluster they can be read with the usual Kubernetes tooling, e.g. `kubectl logs -n univr deployment/user-profiler`.

## Log format

The service's own log lines have the format `<time> <level> [<correlation id>] <logger>: <message>`:

```
2027-01-01 15:17:07,500 INFO [b7e1c2f0-...] up_api.routers.keywords: Query notified for 3f2e1d4c-...: 'rainfall in Verona'
```

The correlation id is the one of the request the line belongs to: the value of its `x-tracking-correlation` header (sent by the DataGEMS gateway), or of `X-Correlation-ID`, or a new id. It is `-` for lines written outside a request, e.g. at startup. The background keyword refresh keeps the id of the query notification that started it. The same id is returned in `correlationId` of an error and sent to the DMM. See [Correlation id](error-codes.md#correlation-id).

To follow one request:

```bash
kubectl logs -n univr deployment/user-profiler | grep <correlation id>
```

## Access logs

Each request served is logged by uvicorn in its standard access log format, with the client address, method, path and status code. These lines do not carry the correlation id:

```
INFO:     10.0.0.12:53124 - "GET /user/3f2e1d4c-.../profile HTTP/1.1" 200 OK
```

## Troubleshooting logs

The service logs the conditions that are hidden from the caller behind a generic error, or handled without failing the request:

| Message | Meaning |
|---|---|
| `JWT validation failed: ...` | A token was rejected (401). The message gives the reason, e.g. an expired signature |
| `Could not reach models endpoint: ...` | The list of available LLM models could not be fetched, so the preferred model name was used as is |
| `Error while calling API: ...` | The LLM call failed (502 to the caller) |
| `LLM reply contains no JSON object: ...` | The LLM replied without any JSON (502 to the caller). The reply is included |
| `LLM reply does not match the expected schema: ...` | The LLM replied with JSON of the wrong shape (502 to the caller) |
| `WARNING: TLS certificate verification for the LLM API is disabled ...` | Printed at startup when `LLM_SSL_VERIFY=false` |

Every error response carries a `correlationId`, also returned in the `x-tracking-correlation` and `X-Correlation-ID` headers. Errors with a 5XX or 424 status, such as a DMM error during `generate-keywords` or `queries_test`, are logged at WARNING level as `<CODE>: <details>`, with that id in the line, and their internal details are not returned to the caller. See [Status & Error Codes](error-codes.md).

## Keyword refresh logs

The keyword refresh runs in the background after a query notification, so its outcome is only visible in the logs. These lines are written by the `up_api.routers.keywords` and `up_api.routers.user` loggers, in the format described above, with the correlation id of the query notification:

| Level | Message | Meaning |
|---|---|---|
| INFO | `Query notified for <user_id>: '<query>'` | A query notification was received and a refresh started |
| INFO | `User <user_id> not in the graph: created from the token` | The user was unknown and was created from the token's claims |
| INFO | `Profile of <user_id> updated at sign-in: [...]` | `POST /user/me` changed these fields, e.g. a new email from the identity provider |
| INFO | `ORCID <orcid_id> imported for <user_id>: <n> keywords, <n> works` | An ORCID record was imported with `PUT /user/me/orcid` |
| INFO | `Refresh of <user_id>: dmm=... llm=... added=[...] refreshed=[...] detail=...` | Outcome of a refresh: `dmm` is `ok` or `error`, `llm` is `ok`, `error` or `skipped` (no new queries), followed by the new and refreshed keywords |
| INFO | `Refresh of <user_id>: notified query already processed: '<query>'` | The notified query had already been processed by an earlier refresh, e.g. when the same query is notified twice |
| WARNING | `Refresh of <user_id>: notified query not found in the DMM after <n> attempts: '<query>'` | The DMM did not have the notified query yet after all the attempts. Any other new queries are still processed, and the missing one is picked up by a later refresh |
| WARNING | `Keyword refresh of <user_id>: <detail>` | The DMM or the LLM failed. Nothing was saved |
| ERROR | `Keyword refresh of <user_id>: unexpected LLM error` | The LLM call raised an unexpected error. The stack trace follows |
| ERROR | `Refresh of <user_id> failed` | The refresh failed for an unexpected reason. The stack trace follows |

To follow the refreshes of one user in the DataGEMS cluster:

```bash
kubectl logs -n univr deployment/user-profiler | grep <user_id>
```

The service does not currently produce structured (JSON) logs or emit accounting entries.
