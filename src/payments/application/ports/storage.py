from typing import Protocol

from payments.domain.entities import Payment


class PaymentStorage(Protocol):
    async def try_add(self, payment: Payment) -> bool:
        """Return False when the idempotency key already exists."""
        ...

    async def get_by_idempotency_key(self, key: str) -> Payment | None: ...
