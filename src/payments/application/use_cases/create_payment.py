from decimal import Decimal

from payments.application.ports.storage import PaymentStorage
from payments.domain.entities import JsonValue, Payment
from payments.domain.enums import Currency


class CreatePayment:
    def __init__(self, storage: PaymentStorage) -> None:
        self._storage = storage

    async def execute(
        self,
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
        if await self._storage.try_add(payment):
            return payment

        existing = await self._storage.get_by_idempotency_key(idempotency_key)
        if existing is None:
            raise RuntimeError("Payment disappeared after an idempotency key conflict")
        return existing
