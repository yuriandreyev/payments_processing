from typing import Protocol

from payments.domain.entities import OutboxEvent


class Broker(Protocol):
    async def connect(self) -> None: ...

    async def publish(self, event: OutboxEvent) -> None:
        """Return after the broker confirms delivery, or raise on failure."""
        ...

    async def close(self) -> None: ...
