from typing import Protocol
from uuid import UUID

from payments.domain.entities import OutboxEvent, Payment


class PaymentStorage(Protocol):
    async def create_with_event(self, payment: Payment, event: OutboxEvent) -> Payment:
        """Commit a new payment and event, or return the matching stored payment."""
        ...


class PaymentReader(Protocol):
    async def get_by_id(self, payment_id: UUID) -> Payment | None: ...
