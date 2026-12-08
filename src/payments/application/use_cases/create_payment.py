from decimal import Decimal

from payments.domain.entities import JsonValue, Payment
from payments.domain.enums import Currency


def create_payment(
    *,
    amount: Decimal,
    currency: Currency,
    description: str,
    idempotency_key: str,
    webhook_url: str,
    metadata: dict[str, JsonValue] | None = None,
) -> Payment:
    return Payment(
        amount=amount,
        currency=currency,
        description=description,
        idempotency_key=idempotency_key,
        webhook_url=webhook_url,
        metadata=metadata if metadata is not None else {},
    )
