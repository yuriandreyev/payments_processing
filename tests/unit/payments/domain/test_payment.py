from dataclasses import replace
from datetime import UTC
from decimal import Decimal

import pytest

from payments.domain.entities import Payment
from payments.domain.enums import Currency, PaymentStatus
from payments.domain.exceptions import InvalidPaymentAmount, InvalidPaymentState


@pytest.fixture
def payment() -> Payment:
    return Payment(
        amount=Decimal("12.34"),
        currency=Currency.EUR,
        description="Order payment",
        idempotency_key="order-123",
        webhook_url="https://example.com/payments",
    )


def test_payment_starts_pending(payment: Payment) -> None:
    assert payment.status is PaymentStatus.PENDING
    assert payment.processed_at is None
    assert payment.created_at.tzinfo is UTC
    assert payment.amount == Decimal("12.34")
    assert payment.metadata == {}


def test_payment_accepts_nested_metadata(payment: Payment) -> None:
    payment = replace(payment, metadata={"order": {"items": ["sku-1", 2]}})
    assert payment.metadata == {"order": {"items": ["sku-1", 2]}}


@pytest.mark.parametrize(
    "amount", ["0", "-1", "Infinity", "NaN", "1.001", "10000000000000000", "0.001"]
)
def test_payment_rejects_invalid_amount(payment: Payment, amount: str) -> None:
    with pytest.raises(InvalidPaymentAmount):
        replace(payment, amount=Decimal(amount))


@pytest.mark.parametrize("status", [PaymentStatus.SUCCEEDED, PaymentStatus.FAILED])
def test_payment_can_be_processed_once(payment: Payment, status: PaymentStatus) -> None:
    payment.mark_processed(status)

    processed_at = payment.processed_at
    assert payment.status is status
    assert processed_at is not None
    assert processed_at.tzinfo is UTC
    assert processed_at >= payment.created_at
    assert replace(payment) == payment

    with pytest.raises(InvalidPaymentState):
        payment.mark_processed(status)
    assert payment.processed_at == processed_at


def test_processing_requires_terminal_status(payment: Payment) -> None:
    with pytest.raises(InvalidPaymentState):
        payment.mark_processed(PaymentStatus.PENDING)
    assert payment.status is PaymentStatus.PENDING
    assert payment.processed_at is None


def test_status_and_processing_timestamp_must_agree(payment: Payment) -> None:
    with pytest.raises(InvalidPaymentState):
        replace(payment, status=PaymentStatus.SUCCEEDED)
    with pytest.raises(InvalidPaymentState):
        replace(payment, processed_at=payment.created_at)
