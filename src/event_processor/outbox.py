import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.storage.postgres import OutboxRow


async def publish_batch(
    sessions: async_sessionmaker[AsyncSession],
    publish: Callable[[OutboxRow], Awaitable[None]],
    batch_size: int,
    timeout: float,
) -> int:
    statement = (
        select(OutboxRow)
        .where(OutboxRow.published_at.is_(None))
        .order_by(OutboxRow.created_at, OutboxRow.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    async with sessions.begin() as session:
        events = (await session.scalars(statement)).all()
        for event in events:
            async with asyncio.timeout(timeout):
                await publish(event)
            event.published_at = datetime.now(UTC)
    return len(events)
