from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from payments.domain.enums import Currency, PaymentStatus

type PaymentOutcome = Literal[PaymentStatus.SUCCEEDED, PaymentStatus.FAILED]


class PaymentService(Protocol):
    async def charge(
        self, *, payment_id: UUID, amount: Decimal, currency: Currency
    ) -> PaymentOutcome:
        """Return SUCCEEDED for an approved charge or FAILED for a decline."""
        ...
