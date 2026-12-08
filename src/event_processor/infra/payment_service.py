from asyncio import sleep
from decimal import Decimal
from random import random, uniform
from uuid import UUID

from event_processor.application.ports.payment_service import PaymentOutcome
from payments.domain.enums import Currency, PaymentStatus


class SimulatedPaymentService:
    async def charge(
        self, *, payment_id: UUID, amount: Decimal, currency: Currency
    ) -> PaymentOutcome:
        await sleep(uniform(2, 5))
        return PaymentStatus.SUCCEEDED if random() < 0.9 else PaymentStatus.FAILED
