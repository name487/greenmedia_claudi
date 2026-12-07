import asyncio
import logging
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .ai import ai_enabled
from . import mailer, plans, sms
from .config import settings
from .routers import ai as ai_router
from .routers import meta as meta_router
from .routers import analytics, auth, clients, content, dashboard, google, reports, reviews, score, seo, tasks, users
from .routers import ai_posts as ai_posts_router
from .routers import google_media as google_media_router
from .routers import google_posts as google_posts_router
from .routers import monthly_report as monthly_report_router
from .routers import google_profile as google_profile_router
from .routers import owner_settings as owner_settings_router
from .routers import plans as plans_router
from .routers import refunds as refunds_router
from .routers import reply_settings
from .routers import settings as settings_router
from .seed import init_db


async def _scheduler(minutes: int) -> None:
    from .jobs import run_once

    while True:
        try:
            logging.getLogger("greenmedia.jobs").info("scheduler: %s", await run_in_threadpool(run_once))
        except Exception:  # noqa: BLE001 — never let the loop die
            logging.getLogger("greenmedia.jobs").exception("scheduler pass failed")
        await asyncio.sleep(minutes * 60)


def _show_app_logs() -> None:
    """uvicorn only prints its own messages; also print ours (SMS sent or refused, scheduler runs, …)."""
    log = logging.getLogger("greenmedia")
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s: %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False


@asynccontextmanager
async def lifespan(_: FastAPI):
    _show_app_logs()
    logging.getLogger("greenmedia.sms").info(sms.describe())
    logging.getLogger("greenmedia.mail").info(mailer.describe())
    logging.getLogger("greenmedia.plans").info(plans.describe())
    init_db(seed_if_empty=settings.seed_demo)
    # With Redis, Celery beat owns scheduling; the in-process loop is only the no-Redis fallback.
    run_loop = settings.scheduler_minutes > 0 and not settings.celery_enabled
    if settings.scheduler_minutes > 0 and settings.celery_enabled:
        logging.getLogger("greenmedia.jobs").info("REDIS_URL set: scheduling runs in Celery beat, in-process scheduler disabled")
    task = asyncio.create_task(_scheduler(settings.scheduler_minutes)) if run_loop else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Green Media AI Command Center API", version="1.0.0", lifespan=lifespan)

# Browsers only: the Django frontend calls the API server-to-server and Flutter is native, so neither needs CORS.
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

for r in (auth, dashboard, clients, score, reply_settings, reviews, content, seo, analytics, reports, tasks, settings_router, google, users):
    app.include_router(r.router)
app.include_router(google.client_router)
app.include_router(ai_posts_router.router)
app.include_router(ai_posts_router.templates_router)
app.include_router(google_posts_router.router)
app.include_router(google_media_router.router)
app.include_router(google_media_router.categories_router)
app.include_router(monthly_report_router.router)
app.include_router(plans_router.router)
app.include_router(plans_router.public)
app.include_router(plans_router.overview)
app.include_router(refunds_router.router)
app.include_router(google_profile_router.router)
for r in (owner_settings_router.router, owner_settings_router.public, owner_settings_router.staff, owner_settings_router.legal_router):
    app.include_router(r)
# Product photos and generated posters/videos (AI Post). Public so the app and Facebook/Instagram can fetch them.
Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")
app.include_router(ai_router.router)
app.include_router(ai_router.client_router)
app.include_router(meta_router.router)
app.include_router(meta_router.client_router)


@app.get("/api/health", tags=["meta"])
def health():
    return {"ok": True, "ai": ai_enabled(), "provider": settings.ai_provider, "model": settings.model, "demo": settings.seed_demo}
