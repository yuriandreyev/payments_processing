import asyncio
from datetime import UTC
from decimal import Decimal

from payments.application.use_cases.create_payment import CreatePayment
from payments.domain.entities import OutboxEvent, Payment
from payments.domain.enums import Currency, PaymentStatus


class RecordingStorage:
    def __init__(self) -> None:
        self.payments: list[Payment] = []

    async def create_with_event(self, payment: Payment, event: OutboxEvent) -> Payment:
        self.payments.append(payment)
        return payment


def test_create_payment_stores_and_returns_new_pending_payment() -> None:
    storage = RecordingStorage()
    use_case = CreatePayment(storage)
    payment = asyncio.run(
        use_case.execute(
            amount=Decimal("12.34"),
            currency=Currency.EUR,
            description="Order payment",
            idempotency_key="order-123",
            webhook_url="https://example.com/payments",
            metadata={"order": 123},
        )
    )

    assert storage.payments == [payment]
    assert payment.amount == Decimal("12.34")
    assert payment.currency is Currency.EUR
    assert payment.description == "Order payment"
    assert payment.idempotency_key == "order-123"
    assert payment.webhook_url == "https://example.com/payments"
    assert payment.metadata == {"order": 123}
    assert payment.status is PaymentStatus.PENDING
    assert payment.created_at.tzinfo is UTC
    assert payment.processed_at is None


def test_create_payment_defaults_to_empty_metadata() -> None:
    use_case = CreatePayment(RecordingStorage())
    payment = asyncio.run(
        use_case.execute(
            amount=Decimal("1.00"),
            currency=Currency.USD,
            description="Order payment",
            idempotency_key="order-124",
            webhook_url="https://example.com/payments",
        )
    )

    assert payment.metadata == {}
