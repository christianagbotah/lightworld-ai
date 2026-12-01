"""FastAPI application factory. FastAPI is the authoritative backend."""
from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from lightworld_ai.api import (
    routes_admin,
    routes_agents,
    routes_auth,
    routes_billing,
    routes_chat,
    routes_code,
    routes_commercial,
    routes_documents,
    routes_feedback,
    routes_health,
    routes_knowledge,
    routes_languages,
    routes_media,
    routes_research,
    routes_research_flow,
    routes_routing,
    routes_sessions,
    routes_sources,
    routes_workspaces,
)
from lightworld_ai.api.deps import FailureThrottle, client_ip
from lightworld_ai.billing.beta_access import (
    ENFORCEMENT_ENFORCED,
    beta_access_dispatch,
)
from lightworld_ai.billing.providers import build_payment_provider
from lightworld_ai.config import Settings, get_settings
from lightworld_ai.db import create_engine_from_url, create_session_factory
from lightworld_ai.documents.validation import build_scanner
from lightworld_ai.gateway import build_chat_provider
from lightworld_ai.gateway.registry import build_embedding_provider
from lightworld_ai.mailer import build_mailer

logger = logging.getLogger("lightworld_ai")

API_PREFIX = "/api/v1"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if app.state.settings.environment != "production" and app.state.settings.auto_create_tables:
        await app.state.engine.dispose()
    yield
    await app.state.engine.dispose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    settings.validate_runtime()

    engine = create_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)

    app = FastAPI(
        title="Lightworld AI",
        version="0.1.0",
        description=(
            "Ghana-first AI platform backend. FastAPI is the authoritative "
            "service: authentication, tenancy, quotas, source permissions and "
            "audit are enforced here."
        ),
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.chat_provider = build_chat_provider(settings)
    # DIRECTIVE 005 Task 3: provider-independent embedding provider, built
    # with the same fail-closed gates as the chat provider (deterministic
    # offline hashing embedder by default; external endpoints require full
    # configuration plus independent verification).
    app.state.embedding_provider = build_embedding_provider(settings)
    # DIRECTIVE 008 Task 7: DISTRIBUTED rate limiting - the window lives
    # in the database so every process/replica enforces ONE shared limit
    # (the per-process in-memory limiter remains an explicit dev-only
    # opt-in via settings.rate_limit_backend="memory").
    from lightworld_ai.api.rate_limits import build_rate_limiter

    app.state.rate_limiter = build_rate_limiter(
        session_factory,
        backend=settings.rate_limit_backend,
        limit=settings.chat_rate_limit_per_minute,
    )
    # DIRECTIVE 006 Task 6: global per-IP request limiter (defence in depth).
    app.state.global_rate_limiter = build_rate_limiter(
        session_factory,
        backend=settings.rate_limit_backend,
        limit=settings.global_rate_limit_per_minute,
    )
    # DIRECTIVE 006 Task 1: configurable secure email delivery (console
    # mailer by default; verified SMTP when fully configured and the
    # operator has set email_delivery_verified - fail-closed otherwise).
    app.state.mailer = build_mailer(settings)
    # DIRECTIVE 006 Task 1: login and password-recovery abuse prevention
    # (sliding-window failure counting with escalating lockout).
    app.state.login_throttle = FailureThrottle(
        max_failures=5, window_seconds=300.0, lockout_seconds=300.0
    )
    app.state.recovery_throttle = FailureThrottle(
        max_failures=10, window_seconds=600.0, lockout_seconds=600.0
    )
    # DIRECTIVE 005 Task 5: payment provider (offline sandbox by default;
    # Hubtel sandbox is an explicitly enabled opt-in with credentials).
    app.state.payment_provider = build_payment_provider(settings)
    app.state.retriever_seed_pending = False
    # DIRECTIVE 006 Task 2: document intelligence (tenant-isolated uploads,
    # size limits, type validation, malware-scanner interface - the honest
    # "none" scanner by default, ClamAV INSTREAM as an operator opt-in).
    app.state.malware_scanner = build_scanner(settings)
    # DIRECTIVE 007 Task 6: media provider registry - EMPTY by default;
    # every Studio/Voice/Vision capability refuses honestly until an
    # operator registers a real provider (no simulation, no fabrication).
    from lightworld_ai.media.providers import MediaProviderRegistry

    app.state.media_provider_registry = MediaProviderRegistry()
    app.state.documents_storage_root = Path(settings.documents_storage_root)

    # DIRECTIVE 012 CORS correction: CORSMiddleware must be the OUTERMOST
    # middleware. Starlette runs middleware in reverse registration order,
    # so middleware registered LATER wraps everything registered EARLIER.
    # Registering CORS here (first) used to put the rate limiter and the
    # beta admission gate OUTSIDE the CORS layer, which meant:
    #   * cross-origin OPTIONS preflights hit the global rate limiter and
    #     could be answered 429 WITHOUT CORS headers (opaque browser
    #     failures instead of a legible refusal);
    #   * 429 and beta-gate refusals left the API with no CORS headers at
    #     all, so browser clients could not even read the error body.
    # The registration now happens LAST (see the beta-gate block below) so
    # CORS wraps every response, including refusals from inner middleware.
    # Credentials stay explicitly disabled: origins are an explicit list
    # (no wildcard), bearer tokens ride the Authorization header, and
    # credentialed wildcard CORS is a browser-security anti-pattern.

    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[no-untyped-def]
        request_id = request.headers.get("X-Request-Id") or str(uuid.uuid4())
        request.state.request_id = request_id
        # DIRECTIVE 006 Task 6: global per-IP rate limiting (defence in
        # depth behind the per-user chat limiter and the login/recovery
        # throttles). Health/readiness probes are exempt so orchestrators
        # and the monitoring runbook never self-throttle.
        exempt = {
            p.strip()
            for p in settings.global_rate_limit_exempt_paths.split(",")
            if p.strip()
        }
        if request.url.path not in exempt:
            from lightworld_ai.api.rate_limits import RateLimitBackend

            limiter: RateLimitBackend = app.state.global_rate_limiter
            if not await limiter.allow(client_ip(request)):
                response = JSONResponse(
                    status_code=429,
                    content={
                        "detail": "global rate limit exceeded; slow down and retry shortly",
                        "request_id": request_id,
                    },
                    headers={"Retry-After": "30", "X-Request-Id": request_id},
                )
                return response

        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response

    # DIRECTIVE 011 Task 5: APPLICATION-LEVEL controlled-beta admission
    # enforcement. An invitation, a redemption and a consent record are
    # FORMS - they never equal access control. When the operator enables
    # LIGHTWORLD_BETA_ACCESS_ENFORCEMENT=enforced, every authenticated
    # /api/v1 request (except health/ready, login and the beta
    # self-service surface) is admitted ONLY with an ACTIVE beta
    # participation. Registration becomes invitation-only. Off by
    # default; enabling it does NOT authorize any deployment.
    if settings.beta_access_enforcement == ENFORCEMENT_ENFORCED:
        app.middleware("http")(
            beta_access_dispatch(settings, session_factory)
        )

    # DIRECTIVE 012 CORS correction (continued): registered LAST so the
    # CORS layer is OUTERMOST and every response - including rate-limit
    # 429s and beta-gate refusals - carries the correct CORS headers, and
    # preflight OPTIONS never reaches the inner middleware stack.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origin_list),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": exc.detail,
                "request_id": getattr(request.state, "request_id", ""),
            },
            headers=getattr(exc, "headers", None)
            or {"X-Request-Id": getattr(request.state, "request_id", "")},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "detail": "request validation failed",
                "errors": exc.errors(),
                "request_id": getattr(request.state, "request_id", ""),
            },
        )

    app.include_router(routes_health.router, prefix=API_PREFIX)
    app.include_router(routes_auth.router, prefix=API_PREFIX)
    app.include_router(routes_sessions.router, prefix=API_PREFIX)
    app.include_router(routes_chat.router, prefix=API_PREFIX)
    app.include_router(routes_sources.router, prefix=API_PREFIX)
    app.include_router(routes_documents.router, prefix=API_PREFIX)
    app.include_router(routes_admin.router, prefix=API_PREFIX)
    app.include_router(routes_billing.router, prefix=API_PREFIX)
    app.include_router(routes_research.router, prefix=API_PREFIX)
    app.include_router(routes_research_flow.router, prefix=API_PREFIX)
    app.include_router(routes_workspaces.router, prefix=API_PREFIX)
    app.include_router(routes_languages.router, prefix=API_PREFIX)
    app.include_router(routes_code.router, prefix=API_PREFIX)
    app.include_router(routes_media.router, prefix=API_PREFIX)
    app.include_router(routes_agents.router, prefix=API_PREFIX)
    # DIRECTIVE 008 Task 2: capability routing in front of the chat stack.
    app.include_router(routes_feedback.router, prefix=API_PREFIX)
    app.include_router(routes_commercial.router, prefix=API_PREFIX)
    app.include_router(routes_routing.router, prefix=API_PREFIX)
    # DIRECTIVE 008 Task 3: advanced retrieval + acquisition endpoints.
    app.include_router(routes_knowledge.router, prefix=API_PREFIX)
    # The capability router is rebuilt lazily (build_router) so honesty
    # flags (code-capable provider, translation provider) reflect the
    # live application state.
    app.state.capability_router = None

    return app
