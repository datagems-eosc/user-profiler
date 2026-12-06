"""
Common DataGEMS error format and FastAPI exception handlers.

Every 4XX/5XX response this service returns is a JSON body in the common
DataGEMS format (datagems-eosc/dg-feature-tracking#9):

    {
      "source":        "streaming_interval_profiler",   # this component
      "code":          "DATASET_NOT_PROFILABLE",        # stable, unique per service
      "visibility":    "user" | "system",               # who the message is for
      "message":       "…",                              # safe, human-readable
      "context":       { … },                            # optional extra detail
      "causes":        [ … ],                            # optional forwarded causes
      "correlationId": "…"                               # ties the body to the logs
    }

Rules enforced here:
  - ALL error responses use this shape, including the ones the framework
    produces by default (request-validation errors, unknown routes,
    authentication/authorization failures, unhandled exceptions).
  - `visibility` is `user` only for messages written for end users (shown by the
    UI as-is); everything else is `system`.
  - Internal information never goes in the body, whatever the visibility: no
    stack traces, no raw exception text, no hosts/URLs, no credentials/tokens,
    no SQL or file paths. Those are logged under the `correlationId` instead.
  - Errors from services we call (DMM) are forwarded: we return our own error
    object and put the upstream status in `causes`, so the initial cause reaches
    the top without leaking the upstream's internal text.

See the "Error codes" page in the component documentation for the full list.
"""


import logging, uuid
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

SOURCE = "user-profiler"
logger = logging.getLogger(__name__)
_REQUIRED = {"source", "code", "visibility", "message"}


#----------------------------------------------------------------------------
# Error classes and helpers for the service's own errors
#---------------------------------------------------------------------------

# class ApiError is the base class for all errors raised by this service
# It is used to generate the JSON error response in the common DataGEMS format
class ApiError(Exception):
    """
    visibility =
        - "user": the message is shown as is by the UI.
        - `log` is internal text, it is only logged, never returned
        - `detail` keeps the old field for existing clients
    """
    def __init__(self, status_code: int, 
                 code: str, 
                 message: str, 
                 visibility: str = "system",
                 context: dict | None = None, 
                 causes: list | None = None,
                 detail=None, 
                 log: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.visibility = visibility
        self.context = context
        self.causes =  causes or []
        self.detail = detail
        self.log = log


def validation_parts(errors: list[dict]) -> tuple[list[dict], list[dict]]:
    """
    pydantic errors             
    """
    ctx = [{"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "message": e["msg"]}
           for e in errors]
    detail = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in errors]
    return ctx, detail



#----------------------------------------------------------------------------
# Forwarding errors from other DataGEMS services
#---------------------------------------------------------------------------


# track the causes of a failed call to another DataGEMS service
def causes_from(response, source: str) -> list[dict]:
    """
    Causes for a failed call to another DataGEMS service: 
        - its error object (+ statusCode),
        - then its own causes unchanged
            -> A body that is not a valid error object is never copied
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    if not (isinstance(body, dict) and _REQUIRED <= body.keys() and body["visibility"] in ("user", "system")):
        return [{"statusCode": response.status_code, "source": source, "code": "UPSTREAM_ERROR",
                 "visibility": "system", "message": f"{source} returned an error"}]
    own = {k: v for k, v in body.items() if k != "causes"}
    return [{**own, "statusCode": response.status_code}, *(body.get("causes") or [])]



#----------------------------------------------------------------------------
# Building the JSON response bodies in the common DataGEMS format
#---------------------------------------------------------------------------
def _cid(request: Request) -> str:
    if not hasattr(request.state, "cid"):
        request.state.cid = (request.headers.get("x-correlation-id") or "")[:64] or str(uuid.uuid4())
    return request.state.cid


def _respond(request: Request, status: int, code: str, message: str, visibility: str = "system",
             context=None, causes=None, detail=None, headers=None) -> JSONResponse:
    cid = _cid(request)
    body = {"source": SOURCE, "code": code, "visibility": visibility, "message": message,
            "correlationId": cid, "detail": message if detail is None else detail}
    if context:
        body["context"] = context
    if causes:
        body["causes"] = causes
    return JSONResponse(body, status_code=status, headers={**(headers or {}), "X-Correlation-ID": cid})


#----------------------------------------------------------------------------
# FastAPI exception handlers
#---------------------------------------------------------------------------


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        if exc.status_code >= 500 or exc.status_code == 424:
            logger.warning("[%s] %s: %s", _cid(request), exc.code, exc.log or exc.message)
        return _respond(request, exc.status_code, exc.code, exc.message, exc.visibility,
                        exc.context, exc.causes, exc.detail)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        # framework errors (unknown route, 405, OAuth2 scheme...): generic text, never exc.detail
        phrase = HTTPStatus(exc.status_code).phrase
        return _respond(request, exc.status_code, f"HTTP_{exc.status_code}", phrase, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        ctx, detail = validation_parts(exc.errors())
        return _respond(request, 422, "VALIDATION_ERROR", "The request is not valid.", "user",
                        context={"errors": ctx}, detail=detail)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        logger.error("[%s] unhandled exception", _cid(request), exc_info=exc)
        return _respond(request, 500, "INTERNAL_ERROR", "Unexpected error.")