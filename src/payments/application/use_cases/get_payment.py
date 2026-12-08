from uuid import UUID

from payments.application.ports.storage import PaymentReader
from payments.domain.entities import Payment


class GetPayment:
    def __init__(self, storage: PaymentReader) -> None:
        self._storage = storage

    async def execute(self, payment_id: UUID) -> Payment | None:
        return await self._storage.get_by_id(payment_id)
