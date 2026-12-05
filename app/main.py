from dotenv import load_dotenv
load_dotenv()

"""Main FastAPI Application initialization, lifespan events, middleware, and route mounting."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncGenerator

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.api.v1.endpoints import health
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.database import create_db_and_tables, engine, module_engine
from app.core.entra_auth import CALLBACK_PATH, EntraAuthMiddleware
from app.core.middleware import FreshnessHeadersMiddleware
from app.core.security import SolarWindsSecurityError
from app.repositories.ci_repository import InventoryUnavailableError
from app.repositories.summary_repository import EmptyDatasetError
from app.workers.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
)
logger = logging.getLogger("itom.main")
FRONTEND_DIR = Path(__file__).resolve().parents[1] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifecycle management handling database migrations and scheduler worker."""
    logger.info("Starting ITOM Portal FastAPI Backend v%s (%s)...", settings.VERSION, settings.ENVIRONMENT)

    # Local development can bootstrap an empty SQLite database. Production
    # schema changes must be applied through Alembic before startup.
    if settings.ENVIRONMENT.lower() != "production":
        try:
            await create_db_and_tables(engine)
        except Exception as exc:
            logger.warning("Auto table creation encountered notice: %s", exc)

    # The deployed VM keeps ingestion enabled by default. Local API contract
    # checks can explicitly disable it without changing the production cadence.
    if settings.SCHEDULER_ENABLED:
        try:
            start_scheduler()
        except Exception as exc:
            logger.warning("Background scheduler startup notice: %s", exc)
    else:
        logger.info("Background scheduler disabled by SCHEDULER_ENABLED=false.")

    try:
        yield
    finally:
        logger.info("Shutting down ITOM Portal FastAPI Backend...")
        try:
            stop_scheduler()
        except Exception as exc:
            logger.warning("Scheduler shutdown notice: %s", exc)
        finally:
            await module_engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="Enterprise IT Operations Management & CMDB Telemetry Async REST API",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

# CORS Configuration
if settings.CORS_ALLOW_CREDENTIALS and any(
    settings._clean_origin(o) == "*" for o in settings.BACKEND_CORS_ORIGINS
):
    raise ValueError("Insecure CORS configuration: Wildcard origin '*' is forbidden when allow_credentials=True.")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)

# Microsoft Entra ID session guard for /api/* (inactive unless AUTH_ENABLED).
app.add_middleware(EntraAuthMiddleware)

# Authoritative Freshness & Read-Only Guard Middleware
app.add_middleware(FreshnessHeadersMiddleware)


# Custom Exception Handlers
@app.exception_handler(InventoryUnavailableError)
async def inventory_unavailable_exception_handler(request: Request, exc: InventoryUnavailableError):
    """Report failed inventory reads without exposing database diagnostics."""
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"error": "Inventory datastore unavailable", "data_available": False},
    )


@app.exception_handler(EmptyDatasetError)
async def empty_dataset_exception_handler(request: Request, exc: EmptyDatasetError):
    """Return HTTP 503 when a telemetry domain has no ingested data."""
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "error": "Telemetry dataset unavailable",
            "detail": str(exc),
            "source_system": exc.source_system,
            "data_source": "NONE",
        },
    )


# Custom Exception Handlers
@app.exception_handler(SolarWindsSecurityError)
async def solarwinds_security_exception_handler(request: Request, exc: SolarWindsSecurityError):
    """Handle forbidden mutating queries or operations."""
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={"error": "Security Violation", "detail": str(exc)},
    )


@app.exception_handler(405)
async def method_not_allowed_exception_handler(request: Request, exc: Exception):
    """Enforce strict read-only error envelope for HTTP 405 Method Not Allowed."""
    headers = {"Allow": "GET, HEAD, OPTIONS"}
    return JSONResponse(
        status_code=405,
        content={
            "error": "Forbidden: SolarWinds/Intune Telemetry API is strictly READ-ONLY.",
            "allowed_methods": ["GET"],
        },
        headers=headers,
    )


# Mount Root Health Probe. The versioned health probe is included by api_router.
app.include_router(health.router)

# Mount API v1 Routes
app.include_router(api_router, prefix=settings.API_V1_STR)


def _portal_shell() -> HTMLResponse:
    """Portal HTML; marks disabled SSO so the browser renders without an extra sign-in check."""
    html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    if not settings.AUTH_ENABLED:
        html = html.replace("<head>", '<head>\n    <meta name="itom-auth" content="off" />', 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.get("/", tags=["Root"])
async def root() -> HTMLResponse:
    """Serve the portal shell on the same origin as its API."""
    return _portal_shell()


@app.get(CALLBACK_PATH, include_in_schema=False)
async def sign_in_callback() -> HTMLResponse:
    """Microsoft returns here after sign-in; the portal shell completes it."""
    return _portal_shell()


@app.get("/dex-reconciliation/", include_in_schema=False)
async def reconciliation_trailing_slash_redirect() -> RedirectResponse:
    """Normalize the reconciliation deep link to one canonical path."""
    return RedirectResponse(url="/dex-reconciliation", status_code=status.HTTP_308_PERMANENT_REDIRECT)


@app.get("/dex-reconciliation", include_in_schema=False)
async def reconciliation_workspace() -> HTMLResponse:
    """Serve the portal shell for the Digital Workspace reconciliation route."""
    return _portal_shell()


# API routes are registered above the static catch-all so `/api/v1/*` and
# health probes always remain authoritative.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="portal")
