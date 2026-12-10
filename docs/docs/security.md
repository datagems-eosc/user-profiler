# Security

Key aspects of the Security checklist and practices that DataGEMS services must pass have been defined in the processes and documents governing the platform development and quality assurance. In this section we present a selected subset of these that are directly, publicly available and affect the usage and configuration of the service.

## Authentication

All endpoints except the health check (`GET /health`), the Api root (`GET /api/v1`) and the OpenAPI documentation require authentication using Bearer tokens in the form of JWTs (JSON Web Tokens). Clients must include a valid token in the Authorization header of each HTTP request, using the following format:

```
Authorization: Bearer <token>
```

The service only accepts JWTs issued by the trusted identity provider, the [DataGEMS AAI service](https://github.com/datagems-eosc/dg-aai). When a token is received, the service:

1. verifies the token signature with the public keys (JWKS) published by the issuer. Only `RS256` signatures are accepted
2. checks that the issuer *iss* claim matches the configured DataGEMS AAI realm
3. checks the expiration *exp* claim, to confirm the token is still valid
4. checks that the audience *aud* claim contains at least one of the allowed audiences. *aud* can be either a single string or a list
5. checks that the token carries at least one of the allowed DataGEMS realm roles (*realm_access.roles* claim): by default `dg_user`, `dg_admin` or `dg_system`

By default the allowed audiences are `user-profiler` and `query-recommender`. The second one is there because the Query Recommender forwards its caller's token to this service. The DataGEMS `datagems` scope now adds `user-profiler` to the tokens in the development realm, so `query-recommender` can be removed, through `OIDC_ALLOWED_AUDIENCES`, once this is confirmed for all the clients calling through the Query Recommender.

Only if all these checks pass will the request be processed. A missing or invalid token results in `401 Unauthorized` (`TOKEN_MISSING`, `TOKEN_INVALID`). A valid token issued for another service results in `403 Forbidden` (`TOKEN_AUDIENCE`), and so does a token without any allowed role (`ROLE_MISSING`). If the public keys cannot be fetched from the issuer, the service answers `503 Service Unavailable` (`JWKS_UNAVAILABLE`). See [Status & Error Codes](error-codes.md).

The public keys are cached in memory for 5 minutes by default, so a key rotation at the issuer can take up to that long to be picked up.

You can check that a token is accepted by calling the `POST /api/v1/authtest` endpoint, described in the [Api Overview](api-overview.md).

The location of the configuration governing this behaviour is described in the relevant [Configuration](configuration.md) section.

## Authorization

Permissions are based on the static DataGEMS realm roles in the verified token, never on anything in the request:

| Endpoints | Allowed callers |
|---|---|
| `/user/me` and its sub-paths, `/orcid/{orcid_id}`, `POST /api/v1/authtest` | any authenticated caller (`dg_user`, `dg_admin` or `dg_system`) |
| `/user/{user_id}` and its sub-paths (`/profile`, `/keywords`, `/queries`, `/generate-keywords`) | the user themselves (the token's subject is `user_id`), or `dg_admin` / `dg_system` |
| `GET /users` and the development endpoints | `dg_admin` / `dg_system` only |

A caller who is not allowed gets `403 Forbidden` (`FORBIDDEN`). The Query Recommender forwards the user's own token, so its calls about that user pass the owner check.

The `/user/me` endpoints only ever act on the user the token belongs to: the user id is taken from the token's subject (*sub* claim), not from the request. Likewise, a query notification only creates a missing user when the user id is the token's own subject.

Because the service reads a user's queries from the DMM only when the caller is that user or an administrator, it does not rely on the DMM to keep users from reading each other's queries.

## Personal data

Full profiles (`GET /user/{user_id}`) include personal data, such as email and date of birth, and the user's query log. Services that only need to personalise their behaviour should use the portable profile (`GET /user/{user_id}/profile`), which leaves these out.

Name, surname and email come from the claims of the user's token (`given_name` or `preferred_username`, `family_name`, `email`), i.e. from the identity provider they signed in with. They are read-only in the service and refreshed at each sign-in (`POST /user/me`), so the identity provider stays their single source of truth. Users can see their data, edit their affiliation, date of birth and location, or delete their profile, through the `/user/me` endpoints.

## ORCID data

ORCID data is always fetched by the service from the [ORCID public Api](https://info.orcid.org/documentation/features/public-api/): clients send only an iD (`PUT /user/me/orcid`), never the record's content, so the publications and the ORCID keywords cannot be made up. The iD is validated (format and check digit) before ORCID is called.

The service does not verify that the iD belongs to the user, though: anyone can import any public ORCID record into their own profile. Verifying it requires the user to sign in to ORCID ("authenticated ORCID iD"), which is not implemented yet.

## Calls to other services

To extract keywords, the service reads the user's queries from the DMM on behalf of the caller, by forwarding the caller's access token as is. There is no token exchange: the token must also be accepted by the DMM, so its audience must include the DMM as well. If the DMM rejects the token, keyword generation answers `424 DMM_ERROR` with the DMM's error in `causes`, and the automatic refresh logs the error. For query notifications, the token is the user's own, forwarded by the Query Recommender, and is kept in memory only for the duration of the background refresh.

The caller's token is never sent to the LLM endpoint, which is called with a dedicated service token, nor to ORCID, whose public Api needs no authentication. Only the ORCID iD is sent to ORCID.

## TLS towards the LLM endpoint

The service verifies the TLS certificate of the LLM endpoint against the system certificate authorities by default. This can be pointed to a specific CA bundle or certificate, or, for development against an endpoint with a self-signed certificate, disabled. Disabling verification prints a warning at startup. See [Configuration](configuration.md).

## Secrets

The LLM token is a secret and must be handled separately from the other configuration values. In the DataGEMS deployment it is kept in Vault and injected into the container as an environment variable. See [Configuration](configuration.md) and [Deployment](deployment.md).
