from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from event_processor.application.ports.payment_service import PaymentService
from payments.domain.entities import Payment
from payments.domain.enums import PaymentStatus


class LockedPaymentStorage(Protocol):
    def lock_payment(
        self, payment_id: UUID
    ) -> AbstractAsyncContextManager[Payment]: ...


class ProcessPayment:
    def __init__(
        self,
        storage: LockedPaymentStorage,
        gateway: PaymentService,
        notify: Callable[[Payment], Awaitable[None]],
    ) -> None:
        self.storage = storage
        self.gateway = gateway
        self.notify = notify

    async def execute(self, payment_id: UUID) -> None:
        async with self.storage.lock_payment(payment_id) as payment:
            if payment.status is PaymentStatus.PENDING:
                outcome = await self.gateway.charge(
                    payment_id=payment.id,
                    amount=payment.amount,
                    currency=payment.currency,
                )
                payment.mark_processed(outcome)

        # A separate transaction makes the result visible before the webhook starts.
        async with self.storage.lock_payment(payment_id) as payment:
            if payment.webhook_sent_at is None:
                await self.notify(payment)
                payment.webhook_sent_at = datetime.now(UTC)
