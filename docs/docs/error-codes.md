# Error codes

Every 4XX/5XX response of the User Profiler API is a JSON body in the common DataGEMS
error format (specification: datagems-eosc/dg-feature-tracking#9). This includes the errors
produced by the framework (validation errors, unknown routes, authentication failures) and
unhandled exceptions.

## Error object

```json
{
  "source": "user-profiler",
  "code": "USER_NOT_FOUND",
  "visibility": "user",
  "message": "The user does not exist.",
  "correlationId": "4f0c2a…",
  "detail": "The user does not exist."
}
```

| Field | Always present | Meaning |
|---|---|---|
| `source` | yes | Component that produced the error: `user-profiler` |
| `code` | yes | Stable error code, unique within this service (listed below). Codes are never reused or renamed |
| `visibility` | yes | `user`: the message is written for end users and can be shown as is. `system`: meant for integrators and operators, the UI shows a generic message |
| `message` | yes | Short description in English |
| `correlationId` | yes | Id of the request, see [Correlation id](#correlation-id). The full details of an error are in the logs under this id |
| `context` | no | Structured details. For validation errors: `context.errors`, a list of `{field, message}` |
| `causes` | when a called service failed | Errors received from the services this one called, closest first, the last one is the initial cause |
| `detail` | yes (legacy) | Kept for clients written before the common format. Same as `message`; for validation errors (422) the list of `{loc, msg, type}`. New clients should use `message` and `context` |

The error body never contains stack traces, raw exception text, hosts or URLs, credentials,
tokens, SQL or file paths: those are only written in the logs.

## Correlation id

Every request has a correlation id, which ties together its error, its log lines and the calls
the service makes for it. The service takes it from the request headers:

1. `x-tracking-correlation`, the header of the DataGEMS platform, sent by the DataGEMS gateway
2. otherwise `X-Correlation-ID`, still accepted until the Query Recommender sends the new header
3. otherwise, or if the header is empty, a new id (a UUID)

If both headers are present, `x-tracking-correlation` is used. The id is cut to 64 characters.

The id is returned in `correlationId` of an error, and in the `x-tracking-correlation` and
`X-Correlation-ID` headers of every response. It is written in every log line of the request
(see [Logging](logging.md)), and sent in `x-tracking-correlation` to the DMM, also by the
keyword refresh that a query notification starts in the background.

## Forwarded errors (`causes`)

When the DMM answers with an error, the User Profiler returns `424 DMM_ERROR` and fills
`causes` with the error object received from the DMM (plus its `statusCode`), followed by
the entries of the DMM's own `causes`, unchanged. If the DMM's body is not a valid error object,
a generic entry is added instead (`code: UPSTREAM_ERROR`, `visibility: system`) and the body is not copied.

## Codes

### Validation and users

| Code | HTTP | Visibility | Meaning | What the caller can do |
|---|---|---|---|---|
| `VALIDATION_ERROR` | 422 | user | The request does not match the expected format. The offending fields are in `context.errors` | Fix the listed fields and retry |
| `INVALID_PROFILE` | 422 | user | The profile resulting from an edit is not valid. Fields in `context.errors` | Fix the data and retry |
| `INVALID_USER_ID` | 422 | system | `user_id` is not a lowercase, hyphenated UUID (dev endpoints) | Use a valid UUID |
| `USER_NOT_FOUND` | 404 | user | The user has no profile in the User Profiler | Create it with `POST /user/me` |
| `USER_ALREADY_EXISTS` | 409 | system | A user with this ID already exists (dev endpoints) | Use `PATCH /user/{user_id}` |

### Authentication

| Code | HTTP | Visibility | Meaning | What the caller can do |
|---|---|---|---|---|
| `TOKEN_MISSING` | 401 | system | No bearer token in the `Authorization` header | Send `Authorization: Bearer <token>` |
| `TOKEN_INVALID` | 401 | system | The token is expired, has a wrong signature or a wrong issuer | Get a new token |
| `TOKEN_AUDIENCE` | 403 | system | The token is valid but not issued for this service | Request a token whose audience includes this service |
| `JWKS_UNAVAILABLE` | 503 | system | The identity provider's public keys cannot be fetched, so the token cannot be checked | Retry later; report the `correlationId` if it persists |

### Called services

| Code | HTTP | Visibility | Meaning | What the caller can do |
|---|---|---|---|---|
| `DMM_ERROR` | 424 | system | The DMM answered with an error. `causes` holds its error, down to the initial cause | Read `causes`, fix the initial cause |
| `DMM_UNREACHABLE` | 502 | system | The DMM could not be reached | Retry later |
| `DMM_BAD_RESPONSE` | 502 | system | The DMM answered with a body this service cannot interpret | Report the `correlationId` to the DMM team |
| `LLM_FAILED` | 502 | system | The LLM could not be reached or returned an invalid response | Retry later |
| `ORCID_INVALID_ID` | 422 | user | The ORCID iD has a wrong format or check digit (expected `0000-0000-0000-0000`) | Check the iD |
| `ORCID_NOT_FOUND` | 404 | user | ORCID has no record for this iD | Check the iD |
| `ORCID_UNREACHABLE` | 502 | system | ORCID could not be reached | Retry later |
| `ORCID_ERROR` | 502 | system | ORCID answered with an error | Retry later |
| `ROLE_MISSING` | 403 | system | The token has no DataGEMS realm role (`dg_*`) | Ask an administrator to assign a DataGEMS role to the account |
| `FORBIDDEN` | 403 | user / system | `user`: `/user/{user_id}` called on another user's profile. `system`: admin-only endpoint called without an administrator role | Use `/user/me` for your own profile, or a token with an administrator role |

### Framework and unexpected errors

| Code | HTTP | Visibility | Meaning | What the caller can do |
|---|---|---|---|---|
| `HTTP_<status>` | same as `<status>` | system | Error raised by the framework: e.g. `HTTP_404` unknown route, `HTTP_405` method not allowed, `HTTP_401` missing credentials in an endpoint that uses the OAuth2 scheme. The message is the standard HTTP phrase | Check the request (path, method, headers) |
| `INTERNAL_ERROR` | 500 | system | Unexpected error. Details are in the logs, never in the response | Report the `correlationId` |

### Only inside `causes`

| Code | Visibility | Meaning |
|---|---|---|
| `UPSTREAM_ERROR` | system | A called service failed without returning a valid error object. Only `statusCode` and `source` are known |

## Notes for operators

- To investigate an error, search the logs for the `correlationId` of the response, e.g.
  `kubectl logs -n univr deployment/user-profiler | grep <correlationId>`. The same id is in the
  logs of the gateway, of the Query Recommender and of the DMM for that request.
- 5XX and 424 errors are logged at WARNING level with the internal text (for example the
  exception of a failed connection to the DMM); unhandled exceptions are logged with the stack trace.
