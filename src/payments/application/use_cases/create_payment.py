from decimal import Decimal

from payments.application.ports.storage import PaymentStorage
from payments.domain.entities import JsonValue, Payment
from payments.domain.enums import Currency


async def create_payment(
    storage: PaymentStorage,
    *,
    amount: Decimal,
    currency: Currency,
    description: str,
    idempotency_key: str,
    webhook_url: str,
    metadata: dict[str, JsonValue] | None = None,
) -> Payment:
    payment = Payment(
        amount=amount,
        currency=currency,
        description=description,
        idempotency_key=idempotency_key,
        webhook_url=webhook_url,
        metadata=metadata if metadata is not None else {},
    )
    await storage.add(payment)
    return payment
