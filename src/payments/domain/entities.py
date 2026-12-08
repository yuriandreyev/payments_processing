from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Context, Decimal
from uuid import UUID, uuid4

from payments.domain.enums import Currency, PaymentStatus
from payments.domain.exceptions import InvalidPaymentAmount, InvalidPaymentState

type JsonValue = (
    None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
)


def validate_amount(amount: Decimal) -> Decimal:
    if not amount.is_finite() or not 0 < amount <= Decimal("9999999999999999.99"):
        raise InvalidPaymentAmount(
            "Payment amount must be positive and fit NUMERIC(18, 2)"
        )
    cents = amount.quantize(Decimal("0.01"), context=Context(prec=18))
    if cents != amount:
        raise InvalidPaymentAmount("Payment amount must be an exact number of cents")
    return cents


@dataclass(kw_only=True)
class Payment:
    amount: Decimal
    currency: Currency
    description: str
    idempotency_key: str
    webhook_url: str
    metadata: dict[str, JsonValue] = field(default_factory=dict)
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: PaymentStatus = PaymentStatus.PENDING
    processed_at: datetime | None = None

    webhook_sent_at: datetime | None = None

    def __post_init__(self) -> None:
        self.amount = validate_amount(self.amount)
        if (self.status is PaymentStatus.PENDING) != (self.processed_at is None):
            raise InvalidPaymentState(
                "Only processed payments have a processing timestamp"
            )

    def mark_processed(self, status: PaymentStatus) -> None:
        if self.status is not PaymentStatus.PENDING:
            raise InvalidPaymentState("Payment has already been processed")
        if status is not PaymentStatus.SUCCEEDED and status is not PaymentStatus.FAILED:
            raise InvalidPaymentState("Processing requires a terminal payment status")

        self.status = status
        self.processed_at = datetime.now(UTC)


@dataclass(kw_only=True)
class OutboxEvent:
    payment_id: UUID
    event_type: str
    payload: dict[str, JsonValue]
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    published_at: datetime | None = None

    @classmethod
    def payment_created(cls, payment: Payment) -> OutboxEvent:
        return cls(
            payment_id=payment.id,
            event_type="payments.new",
            payload={"payment_id": str(payment.id)},
        )
