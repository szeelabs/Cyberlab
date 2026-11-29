"""FastAPI application factory for the Universe Control Plane."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from cyberlab import __version__, autosnap, diskwatch, migrations, reaper
from cyberlab.api.architect import router as architect_router
from cyberlab.api.bundles import router as bundles_router
from cyberlab.api.classes import router as classes_router
from cyberlab.api.desktop import router as desktop_router
from cyberlab.api.environments import router as env_router
from cyberlab.api.files import router as files_router
from cyberlab.api.install import router as install_router
from cyberlab.api.labs import router as labs_router
from cyberlab.api.routes import router
from cyberlab.api.snapshots import router as snapshots_router
from cyberlab.api.terminal import router as terminal_router
from cyberlab.api.troubleshoot import router as troubleshoot_router
from cyberlab.api.vm import router as vm_router
from cyberlab.architect import build_model
from cyberlab.config import Settings, get_settings
from cyberlab.db import Database
from cyberlab.execution import build_provider
from cyberlab.labs import load_labs
from cyberlab.ratelimit import EXEMPT_PREFIXES, RateLimiter, client_key, retry_after_header
from cyberlab.registry import load_registry
from cyberlab.storage import build_store

log = logging.getLogger("cyberlab")


def _recover_interrupted(database: Database) -> None:
    """Machines that were still being created when CyberLab stopped will never finish:
    mark them failed with a plain explanation instead of "provisioning" forever."""
    from sqlalchemy import update

    from cyberlab.db import EnvironmentRecord

    with database.new_session() as s:
        s.execute(
            update(EnvironmentRecord)
            .where(EnvironmentRecord.state == "provisioning")
            .values(
                state="failed",
                last_error="CyberLab restarted while this machine was being created. "
                "Destroy it and create it again.",
            )
        )
        s.commit()


# The web app's own scripts and styles only: no inline scripts, no third-party code.
# 'unsafe-inline' for styles is needed by the terminal widget and progress bars (style
# attributes); it cannot run code.
WEBAPP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data:; font-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


def webapp_csp_for(settings: Settings) -> str:
    """The web app's CSP, also allowing the sign-in provider's address when one is set."""
    if settings.auth_mode == "jwt" and settings.auth_supabase_url:
        return WEBAPP_CSP.replace(
            "connect-src 'self'", f"connect-src 'self' {settings.auth_supabase_url}", 1
        )
    return WEBAPP_CSP


NOT_BUILT = """<!doctype html><meta charset="utf-8"><title>CyberLab</title>
<body style="font-family:system-ui;background:#0e1311;color:#dde7e2;padding:2rem">
<h1>The CyberLab web app isn't built yet</h1>
<p>Build it once, then reload this page:</p>
<pre>cd frontend &amp;&amp; npm ci &amp;&amp; npm run build</pre>
<p>The API itself is running: see
<a style="color:#4fc08d" href="/healthz">/healthz</a>.</p></body>"""

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    is_prod = settings.environment == "production"
    webapp_csp = webapp_csp_for(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if settings.reaper_interval_seconds > 0:
            task = asyncio.create_task(_reaper_loop(app, settings.reaper_interval_seconds))
        yield
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        lifespan=lifespan,
        title="CyberLab Universe Control Plane",
        version=__version__,
        docs_url=None if is_prod else "/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/openapi.json",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    app.state.settings = settings
    app.state.registry = load_registry(settings.registry_dir)
    app.state.labs = load_labs(settings.registry_dir, app.state.registry, settings.quotas)
    app.state.db = Database(settings.database_url)
    if settings.database_auto_migrate:
        migrations.upgrade(app.state.db.engine)
    elif migrations.current(app.state.db.engine) != migrations.head():
        raise RuntimeError("database schema is out of date: run `cyberlab db upgrade`")
    _recover_interrupted(app.state.db)
    app.state.provider = build_provider(settings)
    app.state.architect = build_model(settings, app.state.registry)
    app.state.terminal_sessions = {}
    app.state.active_terminals = {}
    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute, settings.rate_limit_burst)
    app.state.ip_limiter = RateLimiter(
        settings.rate_limit_per_minute * 4, settings.rate_limit_burst * 4
    )
    app.state.snapshot_store = build_store(settings)

    if settings.auth_mode == "dev":
        log.warning("AUTH MODE IS 'dev': every request is the local developer identity")

    @app.middleware("http")
    async def hardening(request: Request, call_next):
        rid = request.headers.get("x-request-id", "")
        if not (0 < len(rid) <= 64 and rid.replace("-", "").isalnum()):
            rid = uuid.uuid4().hex
        request.state.request_id = rid
        limiter: RateLimiter = app.state.rate_limiter
        if limiter.enabled and not request.url.path.startswith(EXEMPT_PREFIXES):
            ip = request.client.host if request.client else None
            # Two buckets: per client (token or IP), and per IP with 4x the allowance, so
            # sending a different fake token on every request doesn't escape the limit.
            wait = max(
                limiter.check(client_key(request.headers.get("authorization"), ip)),
                app.state.ip_limiter.check(f"ip:{ip or 'unknown'}"),
            )
            if wait:
                return JSONResponse(
                    {"detail": "too many requests; slow down"},
                    status_code=429,
                    headers={
                        "Retry-After": retry_after_header(wait),
                        "X-Request-ID": rid,
                        **SECURITY_HEADERS,
                    },
                )
        length = request.headers.get("content-length")
        if request.method == "PUT" and request.url.path.endswith("/files/content"):
            limit = settings.max_upload_bytes
        elif request.method == "POST" and request.url.path == "/v1/workspaces/import":
            limit = settings.max_bundle_bytes
        else:
            limit = settings.max_request_bytes
        if length and (not length.isdigit() or int(length) > limit):
            return JSONResponse(
                {"detail": "request body too large"},
                status_code=413,
                headers={"X-Request-ID": rid, **SECURITY_HEADERS},
            )
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        if request.url.path.startswith("/app"):
            response.headers.setdefault("Content-Security-Policy", webapp_csp)
        for k, v in SECURITY_HEADERS.items():
            if k == "Content-Security-Policy" and request.url.path == "/docs":
                continue  # Swagger UI (dev only) needs its own scripts
            response.headers.setdefault(k, v)
        return response

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
            allow_credentials=False,
        )

    app.include_router(router)
    app.include_router(architect_router)
    app.include_router(desktop_router)
    app.include_router(troubleshoot_router)
    app.include_router(install_router)
    app.include_router(labs_router)
    app.include_router(classes_router)
    app.include_router(vm_router)
    app.include_router(bundles_router)
    app.include_router(env_router)
    app.include_router(files_router)
    app.include_router(snapshots_router)
    app.include_router(terminal_router)
    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
    _mount_webapp(app, Path(settings.webapp_dir))
    return app


def _mount_webapp(app: FastAPI, directory: Path) -> None:
    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse("/app/")

    if (directory / "index.html").is_file():
        app.mount("/app", StaticFiles(directory=directory, html=True), name="webapp")
    else:

        @app.get("/app", include_in_schema=False)
        @app.get("/app/{_path:path}", include_in_schema=False)
        def not_built(_path: str = "") -> HTMLResponse:
            return HTMLResponse(NOT_BUILT, status_code=503)


def reap_now(app: FastAPI) -> list:
    settings, provider = app.state.settings, app.state.provider
    store = getattr(app.state, "snapshot_store", None)

    def on_stopped(db, rec) -> None:
        if store is not None:
            autosnap.after_stop(db, rec, settings, provider, store)

    with app.state.db.new_session() as db:
        actions = reaper.run_once(
            db, provider, active=set(app.state.active_terminals), on_stopped=on_stopped
        )
        if store is not None:
            for name in autosnap.run_daily(db, provider, store, settings):
                log.info("daily snapshot: %s", name)
        every = settings.storage_check_interval_seconds
        last = getattr(app.state, "storage_checked_at", None)
        if every and (last is None or time.monotonic() - last >= every):
            app.state.storage_checked_at = time.monotonic()
            for c in diskwatch.check_once(db, provider):
                if c.action != "ok":
                    log.info("storage: %s %s (%d bytes)", c.action, c.name, c.used_bytes)
        return actions


async def _reaper_loop(app: FastAPI, interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            actions = await asyncio.to_thread(reap_now, app)
            for a in actions:
                log.info("reaper: %s %s (%s) ok=%s", a.action, a.name, a.reason, a.ok)
        except Exception:  # noqa: BLE001 - the loop must survive one bad run
            log.exception("reaper run failed")


def app_factory() -> FastAPI:  # for `uvicorn --factory cyberlab.main:app_factory`
    return create_app()
