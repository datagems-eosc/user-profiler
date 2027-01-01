from contextlib import asynccontextmanager
import logging
import os

from fastapi import Depends, FastAPI
from fastapi.responses import RedirectResponse

from .resources import security
from .resources.graph_helpers import init_db, close_db
from .routers import dev, keywords, user
from .resources.errors import register_error_handlers
from .resources import correlation

# configuring the logger to track the refresh process; [%(cid)s] is the request's correlation id
correlation.install_log_records()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(cid)s] %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield
    close_db()


# Release tag and commit, baked into the image by the CI build ("dev" when run locally)
APP_VERSION = os.getenv("APP_VERSION", "dev")
APP_COMMIT = os.getenv("APP_COMMIT", "unknown")

app = FastAPI(
    title="User Profiler API",
    version=APP_VERSION,
    openapi_url="/api/v1/openapi.json",
    docs_url="/api/v1/swagger",
    redoc_url="/api/v1/redoc",
    root_path=os.getenv("ROOT_PATH", ""),
    lifespan=lifespan,
)

# handling errors in a uniform way (aacording to the DataGEMS format)
register_error_handlers(app)
# correlation id of each request (x-tracking-correlation), in logs, errors and calls to the DMM
app.add_middleware(correlation.CorrelationMiddleware)


@app.get("/", include_in_schema=False)
async def home():
    return RedirectResponse(url="/api/v1")


@app.get("/health", tags=["health"])
async def health():
    """Liveness check with the running version. No token needed."""
    return {"status": "ok", "version": APP_VERSION, "commit": APP_COMMIT}


@app.get("/api/v1")
async def api_home():
    return {"message": "User Profiler API V1 is running"}


# Every route on these routers requires a bearer token with this API in its audience
protected = [Depends(security.require_app_scope)]

# The order matters: /user/me/... must be registered before /user/{user_id}/...
#   - queries before user: GET /user/me/keywords vs GET /user/{user_id}/keywords
#   - user before dev:     POST /user/me vs POST /user/{user_id}
app.include_router(keywords.router, dependencies=protected)
app.include_router(user.router, dependencies=protected)
app.include_router(dev.router,  dependencies=protected + security.ADMIN_ONLY) # administrator only endpoints
app.include_router(security.router, prefix="/api/v1")
