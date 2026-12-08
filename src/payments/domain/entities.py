from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from payments.domain.enums import Currency, PaymentStatus
from payments.domain.exceptions import InvalidPaymentAmount, InvalidPaymentState

type JsonValue = (
    None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]
)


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

    def __post_init__(self) -> None:
        if not self.amount.is_finite() or self.amount <= 0:
            raise InvalidPaymentAmount("Payment amount must be finite and positive")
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
