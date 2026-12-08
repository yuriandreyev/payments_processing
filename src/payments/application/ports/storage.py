from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

from payments.domain.entities import OutboxEvent, Payment


class PaymentStorage(Protocol):
    async def create_with_event(self, payment: Payment, event: OutboxEvent) -> Payment:
        """Commit a new payment and event, or return the matching stored payment."""
        ...


class PaymentReader(Protocol):
    async def get_by_id(self, payment_id: UUID) -> Payment | None: ...


class OutboxStorage(Protocol):
    def claim_batch(
        self, limit: int
    ) -> AbstractAsyncContextManager[Sequence[OutboxEvent]]:
        """Lock pending events and mark the batch published on successful exit."""
        ...
