import asyncio
import logging
import math
import os
from collections.abc import Callable
from functools import partial

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from event_processor.application.ports.broker import Broker
from event_processor.infra.broker.rabbit import RabbitPublisher
from event_processor.outbox import publish_batch
from payments.application.ports.storage import OutboxStorage
from payments.infrastructure.storage.outbox import PostgresOutboxStorage

logger = logging.getLogger(__name__)


def seconds(name: str, default: str) -> float:
    value = float(os.getenv(name, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


async def poll_forever(
    storage: OutboxStorage,
    create_broker: Callable[[], Broker],
    batch_size: int,
    timeout: float,
    idle: float,
    backoff: float,
) -> None:
    while True:
        broker = create_broker()
        try:
            async with asyncio.timeout(timeout):
                await broker.connect()
            while True:
                count = await publish_batch(storage, broker, batch_size, timeout)
                if not count:
                    await asyncio.sleep(idle)
        except Exception:
            logger.exception("Outbox polling failed; retrying")
        finally:
            try:
                async with asyncio.timeout(timeout):
                    await broker.close()
            except Exception:
                logger.exception("Could not close RabbitMQ connection")
        await asyncio.sleep(backoff)


async def run() -> None:
    batch_size = int(os.getenv("OUTBOX_BATCH_SIZE", "5"))
    if not 1 <= batch_size <= 32:
        raise ValueError("OUTBOX_BATCH_SIZE must be between 1 and 32")
    timeout = seconds("OUTBOX_PUBLISH_TIMEOUT", "5")
    idle = seconds("OUTBOX_POLL_INTERVAL", "1")
    backoff = seconds("OUTBOX_RETRY_INTERVAL", "3")
    url = os.environ["RABBITMQ_URL"]
    engine = create_async_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    sessions = async_sessionmaker(engine)
    try:
        await poll_forever(
            PostgresOutboxStorage(sessions),
            partial(RabbitPublisher, url, timeout),
            batch_size,
            timeout,
            idle,
            backoff,
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
