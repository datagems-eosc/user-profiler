# Maintenance

The service is part of the DataGEMS platform offered through an existing deployment, following the DataGEMS release and deployment procedures over a managed infrastructure along with the maintenance activities that are scheduled within the platform. The purpose of this section is not to detail the maintenance activities put in place by the DataGEMS team.

## Healthchecks

`GET /health` does not require authentication and answers `200 OK` as soon as the service is up, with the running version and the git commit it was built from. It can be used as a liveness check, and to see which version is deployed:

```bash
curl https://datagems-dev.scayle.es/up/health
```

```json
{ "status": "ok", "version": "v1.0.1", "commit": "a5136766f6eb60337a8be7004595c9fe7e2ebf7b" }
```

A locally started service reports `"version": "dev"` and `"commit": "unknown"`. The Api root, `GET /api/v1`, also answers without authentication, with `{ "message": "User Profiler API V1 is running" }`.

These checks do not cover the database or the underpinning services. To also verify authentication and the database end to end, call `GET /user/me` with a valid token (or `GET /users`, with an administrator's token). To verify the DMM connection, use `GET /user/{user_id}/queries_test` with an administrator's token.

In Kubernetes, the readiness of the container is checked with a TCP probe on port 5000.

## Versions & Updates

The service follows a semantic versioning scheme and structures versions as MAJOR.MINOR.PATCH:

* MAJOR (X.0.0): Breaking changes that are incompatible with previous versions.
* MINOR (X.Y.0): New features added in a backward-compatible way.
* PATCH (X.Y.Z): Bug fixes and security patches that do not affect compatibility.

Versions start from `v1.0.0`. The git tag, the Docker image tag and the GitHub milestone of a release all carry the same name, e.g. `v1.0.1`. A release is made as follows:

1. the issues and pull requests of the next release are collected in a GitHub milestone named `vNext`, labelled `breaking-change`, `enhancement` or `bug`
2. the version is chosen from what the milestone contains, and the milestone is renamed to it. Its description holds the release summary, and states breaking changes and the versions of other DataGEMS components it requires
3. a `vX.Y.Z` tag is pushed on `main`. This builds and publishes the matching Docker image, and publishes the GitHub Release with the release notes, as described in [Automations](automations.md)

Tags are never moved or deleted: a faulty release is fixed by a new PATCH release. The release notes of every version are on the repository's [Releases](https://github.com/datagems-eosc/user-profiler/releases) page.

The development deployment is updated with each release. Production is updated as part of the DataGEMS platform releases.

Keywords saved by older versions, before keyword timestamps existed, are stamped the next time the user's profile is saved.

## Backups

All state is kept in the Grafeo database folder (`GRAFEO_DB_PATH`), as described in [Data Stores](datastore.md). Backing up the service means copying that folder. To get a consistent copy, take it while the service is stopped, or from a snapshot of the persistent volume.

To keep backups of the state, the copy must be scheduled to run in a consistent manner.

## Troubleshooting

Troubleshooting is primarily done through the logs, described in the respective [logging](logging.md) section. Common symptoms and their usual causes are:

* **401 on every call**: the token is expired, or was issued by a different realm than `OIDC_ISSUER_URL`
* **403 `TOKEN_AUDIENCE` on every call**: the token audience contains neither `user-profiler` nor `query-recommender`
* **403 `ROLE_MISSING` on every call**: the token carries none of the roles in `OIDC_ALLOWED_ROLES`. The user or client needs a DataGEMS realm role (`dg_user`, `dg_admin` or `dg_system`) in the DataGEMS AAI
* **403 `FORBIDDEN`**: the caller asked for another user's data, or for an administrative endpoint, without `dg_admin` or `dg_system`
* **All users disappear after a redeploy**: `GRAFEO_DB_PATH` is not on a persistent volume
* **Keyword generation answers 424 `DMM_ERROR` with a 401 or 403 in `causes`**: the token is not accepted by the DMM. It needs the DMM audience as well
* **Keyword generation answers 502 `LLM_FAILED`**: the LLM endpoint is unreachable, `LLM_TOKEN` is wrong, or TLS verification is failing (look for `CERTIFICATE_VERIFY_FAILED` in the logs)
* **Keyword generation always returns an empty list**: the DMM has no queries for that user id. Check that the profile was created with the same id the DMM logs the user under
* **Keywords do not update after the user's queries**: look for the user's id in the logs. No `Query notified` line means the Query Recommender is not sending notifications. A `Refresh of ...` line with `dmm=error` or `llm=error` gives the cause, as for keyword generation above. Repeated `notified query not found in the DMM` warnings mean the DMM is slow to record queries, or `DMM_URL` points to another DMM instance than the one the platform writes to
* **`notified query already processed` in the logs**: the same query was notified more than once, e.g. by a client that sends each query twice. The later notifications find no new queries and change nothing, so this is harmless
