"""Worker entry point: polls IMAP for new homework submissions and processes them."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import settings
from app.database import Base
from app.worker.processor import EmailProcessor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("worker")


async def main() -> None:
    engine = create_async_engine(settings.database_url, echo=False)

    # Create tables if they don't exist
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    processor = EmailProcessor(session_factory)

    stop_event = asyncio.Event()

    def _shutdown(signum, frame):
        logger.info("Received signal %s, shutting down...", signum)
        stop_event.set()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    await processor.connect()
    logger.info(
        "Worker started. Polling every %d seconds.", settings.poll_interval_seconds
    )

    try:
        while not stop_event.is_set():
            try:
                stats = await processor.run_once()
                if stats["total"] > 0:
                    logger.info("Poll stats: %s", stats)
            except Exception:
                logger.exception("Error during poll cycle")

            # Wait with interruptible sleep
            try:
                await asyncio.wait_for(
                    stop_event.wait(), timeout=settings.poll_interval_seconds
                )
            except asyncio.TimeoutError:
                pass
    finally:
        await processor.disconnect()
        await engine.dispose()
        logger.info("Worker stopped.")


if __name__ == "__main__":
    asyncio.run(main())
