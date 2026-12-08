from typing import Protocol

from payments.domain.entities import OutboxEvent, Payment


class PaymentStorage(Protocol):
    async def create_with_event(self, payment: Payment, event: OutboxEvent) -> Payment:
        """Commit a new payment and event, or return the matching stored payment."""
        ...
