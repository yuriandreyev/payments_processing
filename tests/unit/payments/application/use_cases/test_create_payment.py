from datetime import UTC
from decimal import Decimal

from payments.application.use_cases.create_payment import create_payment
from payments.domain.enums import Currency, PaymentStatus


def test_create_payment_returns_new_pending_payment() -> None:
    payment = create_payment(
        amount=Decimal("12.34"),
        currency=Currency.EUR,
        description="Order payment",
        idempotency_key="order-123",
        webhook_url="https://example.com/payments",
        metadata={"order": 123},
    )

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
    payment = create_payment(
        amount=Decimal("1.00"),
        currency=Currency.USD,
        description="Order payment",
        idempotency_key="order-124",
        webhook_url="https://example.com/payments",
    )

    assert payment.metadata == {}
