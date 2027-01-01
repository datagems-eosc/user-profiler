# Quality Assurance

Key aspects of the Quality Assurance checklist that DataGEMS services must pass have been defined in the processes and documents governing the platform development and quality assurance. In this section we present a selected subset of these that are directly, publicly available.

## Reproducible builds

The service dependencies are pinned in the `uv.lock` file of the code repository, and the Docker image is built from that lock file (`uv sync --frozen`). Every published image is tagged with the version tag of the commit it was built from. See [Automations](automations.md).

## Input handling

All request bodies are validated against their models before they reach the database. Values written to the graph are escaped before being placed in GQL queries, so that user supplied text cannot alter the queries. User ids given by callers must be canonical UUIDs.

## Output validation

As keywords are produced by an LLM, the service does not trust its output. The LLM is asked to reply in a fixed JSON format, constrained with a JSON schema where the endpoint supports it. Every reply is then validated against that format, and the keywords are trimmed and de-duplicated before being returned. Replies that cannot be validated are reported to the caller as a 502 instead of being passed on, or, in the automatic refresh, logged and discarded without changing the profile. Keywords from `generate-keywords` are only proposals, saved only when explicitly appended to the profile. Keywords from the automatic refresh are saved, but age like any other session keyword, and users can review them through `GET /user/me/keywords`.

## Testing

Automated tests are in the `up_api/test` folder of the code repository, and run with [pytest](https://docs.pytest.org/) (`uv run pytest`). They use simulated tokens, so they need neither the DataGEMS AAI nor the DMM or the LLM:

* `test_authorization.py` checks the permissions described in [Security](security.md#authorization): a `dg_user` on their own and on another user's data, a token without any DataGEMS role or without `realm_access`, a token for another audience, and the `dg_admin` and `dg_system` roles on the user and administrative endpoints
* `test_errors.py` checks that errors follow the common format described in [Status & Error Codes](error-codes.md)
* `test_correlation.py` checks the [correlation id](error-codes.md#correlation-id): which header is used, and that the id is in the errors, in the logs and in the calls to the DMM, also from the background keyword refresh

The tests are run locally before a release. They are not run automatically on each push yet.

The end to end example scripts in the [examples](https://github.com/datagems-eosc/user-profiler/tree/main/examples) folder exercise the endpoints against a local or deployed instance, starting from and returning to an empty database. They can be used as a smoke test, as shown in [Onboarding](onboarding.md).

The Streamlit interface described in [Onboarding](onboarding.md) can be used for manual, end to end testing, including the DMM and LLM integration and the `/user/me` endpoints used by the DataGEMS user interface.
