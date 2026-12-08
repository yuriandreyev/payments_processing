import asyncio
from collections.abc import Awaitable, Callable

from payments.application.ports.storage import OutboxStorage
from payments.domain.entities import OutboxEvent


async def publish_batch(
    storage: OutboxStorage,
    publish: Callable[[OutboxEvent], Awaitable[None]],
    batch_size: int,
    timeout: float,
) -> int:
    async with storage.claim_batch(batch_size) as events:
        for event in events:
            async with asyncio.timeout(timeout):
                await publish(event)
        return len(events)
