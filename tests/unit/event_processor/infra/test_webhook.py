import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest

from event_processor.infra.webhook import send_webhook
from payments.domain.entities import Payment
from payments.domain.enums import Currency
from payments.domain.exceptions import InvalidPaymentState


def test_webhook_requires_processing_timestamp() -> None:
    payment = Payment(
        amount=Decimal("1.00"),
        currency=Currency.USD,
        description="order",
        idempotency_key="order-1",
        webhook_url="https://example.test/webhook",
    )
    client = AsyncMock(spec=httpx.AsyncClient)
    with pytest.raises(InvalidPaymentState, match="processing timestamp"):
        asyncio.run(send_webhook(client, payment))
    client.post.assert_not_awaited()
