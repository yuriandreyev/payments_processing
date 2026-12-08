import asyncio

from event_processor.application.ports.broker import Broker
from payments.application.ports.storage import OutboxStorage


async def publish_batch(
    storage: OutboxStorage,
    broker: Broker,
    batch_size: int,
    timeout: float,
) -> int:
    async with storage.claim_batch(batch_size) as events:
        for event in events:
            async with asyncio.timeout(timeout):
                await broker.publish(event)
        return len(events)
