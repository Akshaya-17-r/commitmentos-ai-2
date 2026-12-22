"""CommitmentOS AI API — Phase 1: sign-in and role dashboards. Phase 2: Gmail + AI tasks. Phase 3: calendar, leave, holidays.
Phase 4: Excel/CSV import of holidays and leave. Phase 5: delegation and follow-ups. Phase 6: meeting scheduler."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import db, followups, mailsync
from .config import get_settings
from .routers import auth, calendar, dashboard, delegation, gmail, imports, leave, meetings, tasks, users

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
    loop, fu = mailsync.SyncLoop(), followups.FollowUpLoop()
    loop.start()
    fu.start()
    yield
    loop.stop()
    fu.stop()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title=f"{s.app_name} API", version="3.6.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[s.frontend_origin], allow_credentials=True,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-Requested-With"])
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

    @app.get("/api/health")
    def health() -> dict:
        ok = db.ping()
        return {"ok": ok, "database": "connected" if ok else "not connected — check MONGODB_URI in backend/.env"}

    return app


app = create_app()
