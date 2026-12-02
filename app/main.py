from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from alembic import command
from alembic.config import Config
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import load_settings
from app.database.engine import create_engine, create_session_factory
from app.handlers import common, student
from app.handlers.tutor import tutor_router
from app.middlewares.db import DbAndRoleMiddleware
from app.services.notifications import run_daily_schedule_sync, run_notification_tick

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def run_migrations() -> None:
    """Apply Alembic migrations safely on startup without losing existing data."""
    alembic_cfg = Config("alembic.ini")
    command.upgrade(alembic_cfg, "head")


async def main() -> None:
    settings = load_settings()

    logger.info("Running database migrations...")
    await asyncio.to_thread(run_migrations)

    engine = create_engine(settings.database_url)
    session_factory = create_session_factory(engine)

    # Initial sync of recurring lessons
    await run_daily_schedule_sync(session_factory, settings)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.update.middleware(DbAndRoleMiddleware(session_factory=session_factory, settings=settings))

    dp.include_router(common.router)
    dp.include_router(tutor_router)
    dp.include_router(student.router)

    scheduler = AsyncIOScheduler(timezone=settings.tz)
    scheduler.add_job(
        run_notification_tick,
        trigger=IntervalTrigger(seconds=30),
        args=[bot, session_factory, settings],
        id="notification_tick",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.add_job(
        run_daily_schedule_sync,
        trigger=CronTrigger(hour=3, minute=0, timezone=settings.tz),
        args=[session_factory, settings],
        id="daily_schedule_sync",
        replace_existing=True,
        max_instances=1,
    )
    scheduler.start()
    logger.info("Bot and scheduler started (timezone=%s).", settings.timezone)

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await engine.dispose()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())

