from contextlib import asynccontextmanager
import logging
import re
from time import perf_counter
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm.exc import StaleDataError

from app.api import academic_calendar, agent, auth, courses, dashboard, deadline_radar, exports, health, materials, reset, study_plans, study_preferences, tasks
from app.auth_database import init_auth_db
from app.api.errors import database_capacity_handler, http_exception_handler, stale_data_exception_handler, validation_exception_handler
from app.config import ensure_runtime_directories, settings
from app.database import SessionLocal, init_db
from app.services.demo_data import ensure_demo_data
from app.request_limits import RequestBodyLimit
from app.services.auth import get_current_user


logger = logging.getLogger("learning_assistant.api")
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_runtime_directories()
    init_auth_db()
    init_db()
    if settings.demo_mode:
        with SessionLocal() as db:
            if ensure_demo_data(db):
                logger.info("demo_data_seeded")
    yield


app = FastAPI(
    title="学伴管家 API",
    description="学习 DDL 与资料管理智能体后端服务",
    version="0.1.0",
    openapi_url=None if settings.app_env.lower() == "production" else "/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(OperationalError, database_capacity_handler)
app.add_exception_handler(StaleDataError, stale_data_exception_handler)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    supplied_request_id = request.headers.get("X-Request-ID", "")
    request_id = supplied_request_id if REQUEST_ID_PATTERN.fullmatch(supplied_request_id) else uuid4().hex[:16]
    started = perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("request_failed request_id=%s method=%s path=%s", request_id, request.method, request.url.path)
        raise
    duration_ms = (perf_counter() - started) * 1000
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Request-ID"] = request_id
    if request.url.path.startswith("/api/academic-calendar/integrations/njust"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
        response.headers["Pragma"] = "no-cache"
    logger.info(
        "request_completed request_id=%s method=%s path=%s status=%s duration_ms=%.1f",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, _exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled server exception",
        exc_info=(type(_exc), _exc, _exc.__traceback__),
    )
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "INTERNAL_ERROR", "message": "服务器内部错误，请稍后重试"}},
    )


app.add_middleware(RequestBodyLimit)

app.include_router(health.router)
app.include_router(auth.router)
protected = [Depends(get_current_user)]
app.include_router(courses.router, dependencies=protected)
app.include_router(academic_calendar.router, dependencies=protected)
app.include_router(materials.router, dependencies=protected)
app.include_router(tasks.router, dependencies=protected)
app.include_router(deadline_radar.router, dependencies=protected)
app.include_router(dashboard.router, dependencies=protected)
app.include_router(study_plans.router, dependencies=protected)
app.include_router(exports.router, dependencies=protected)
app.include_router(reset.router, dependencies=protected)
app.include_router(study_preferences.router, dependencies=protected)
app.include_router(agent.router, dependencies=protected)
