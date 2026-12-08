from typing import Protocol

from payments.domain.entities import Payment


class PaymentStorage(Protocol):
    async def add(self, payment: Payment) -> None: ...
