"""CommitmentOS AI API — Phase 1: sign-in and role dashboards. Phase 2: Gmail + AI tasks. Phase 3: calendar, leave, holidays.
Phase 4: Excel/CSV import of holidays and leave. Phase 5: delegation and follow-ups. Phase 6: meeting scheduler. Phase 7: Jira sync. Phase 8: AI assistant. Phase 9: Ollama, LangGraph, n8n. Phase 10: projects."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import chatops, db, followups, jira, mailsync, slack, teams
from .config import get_settings
from .routers import assistant, auth, calendar, chat, dashboard, delegation, extras, gmail, imports, integrations, jira_routes, leave, meetings, planning, privacy, projects, reports, tasks, timesheets, users

log = logging.getLogger("commitmentos")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    try:
        if db._db is None:  # tests connect their own stand-in first
            db.connect()
        log.info("Connected to MongoDB database '%s'", s.mongodb_db)
    except Exception as e:  # keep serving /api/health so the problem is visible in the browser
        log.error("Could not connect to MongoDB: %s", e)
    loops = [mailsync.SyncLoop(), followups.FollowUpLoop(), jira.JiraLoop()]
    if s.slack_socket:
        loops.append(slack.SocketLoop())  # /commitment, buttons and messages over an outgoing websocket
    if s.slack_configured or s.teams_workflow_url:
        loops.append(chatops.DigestLoop())
    if s.teams_graph_configured and s.teams_sync_minutes > 0:
        loops.append(teams.TeamsLoop())
    for lp in loops:
        lp.start()
    yield
    for lp in loops:
        lp.stop()


def _mount_website(app: FastAPI, s) -> None:
    """On a host such as Render one server gives both the API and the built website, so the
    sign-in cookie stays on one address. Locally start.bat runs the website separately."""
    from pathlib import Path
    from fastapi import HTTPException
    from fastapi.responses import FileResponse
    dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if not (s.serve_frontend and (dist / "index.html").is_file()):
        return
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def website(path: str):
        if path.startswith("api/") or path == "api":
            raise HTTPException(404, "Not found.")
        f = (root / path).resolve()
        if path and f.is_file() and root in f.parents:
            resp = FileResponse(f)
            if path.startswith("assets/"):  # file names carry a content hash
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return resp
        resp = FileResponse(root / "index.html")  # the website's own routes, e.g. /dashboard
        resp.headers["Cache-Control"] = "no-cache"
        return resp


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=f"{s.app_name} API", version="3.19.0", lifespan=lifespan)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):  # a bug: answer in JSON the page can show, and keep the details on this computer
        import traceback, uuid
        from pathlib import Path
        from fastapi.responses import JSONResponse
        ref = uuid.uuid4().hex[:8]
        log.error("Unexpected error %s on %s %s", ref, request.method, request.url.path, exc_info=exc)
        try:  # the traceback names code lines only, never request data or keys
            d = Path(__file__).resolve().parent.parent / "logs"
            d.mkdir(exist_ok=True)
            with open(d / "errors.log", "a", encoding="utf-8") as f:
                f.write(f"--- {ref} {request.method} {request.url.path}\n{''.join(traceback.format_exception(exc))}\n")
        except OSError:
            pass
        where = ""
        tb = traceback.extract_tb(exc.__traceback__)
        if tb:  # name the code line, never values: e.g. "ZoneInfoNotFoundError at tasks.py:41"
            where = f" {type(exc).__name__} at {Path(tb[-1].filename).name}:{tb[-1].lineno}."
        return JSONResponse({"detail": f"Something went wrong on the server (error {ref}).{where} The details are in backend/logs/errors.log."},
                            status_code=500)

    @app.middleware("http")
    async def security_headers(request, call_next):  # Phase 17
        resp = await call_next(request)
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "same-origin")
        h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if request.url.path.startswith("/api/"):
            h.setdefault("Cache-Control", "no-store")  # personal data never sits in a shared cache
            h.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        return resp

    app.add_middleware(CORSMiddleware, allow_origins=[s.frontend_origin], allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-Requested-With", "X-CommitmentOS-Key"])
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(dashboard.router)
    app.include_router(gmail.router)
    app.include_router(tasks.router)
    app.include_router(calendar.router)
    app.include_router(leave.router)
    app.include_router(imports.router)
    app.include_router(delegation.router)
    app.include_router(meetings.router)
    app.include_router(jira_routes.router)
    app.include_router(assistant.router)
    app.include_router(integrations.router)
    app.include_router(projects.router)
    app.include_router(planning.router)
    app.include_router(chat.router)
    app.include_router(timesheets.router)
    app.include_router(reports.router)
    app.include_router(privacy.router)
    app.include_router(extras.router)

    @app.get("/api/health")
    def health() -> dict:
        ok = db.ping()
        return {"ok": ok, "database": "connected" if ok else "not connected — check MONGODB_URI in backend/.env"}

    _mount_website(app, s)  # last, so every /api route is matched first
    return app


app = create_app()
