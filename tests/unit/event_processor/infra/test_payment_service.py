import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from event_processor.application.ports.payment_service import PaymentService
from event_processor.infra import payment_service
from payments.domain.enums import Currency, PaymentStatus


@pytest.mark.parametrize(
    ("draw", "expected"),
    [(0.899999, PaymentStatus.SUCCEEDED), (0.9, PaymentStatus.FAILED)],
)
def test_simulated_charge(
    monkeypatch: pytest.MonkeyPatch, draw: float, expected: PaymentStatus
) -> None:
    delay = Mock(return_value=3.25)
    sleep = AsyncMock()
    monkeypatch.setattr(payment_service, "uniform", delay)
    monkeypatch.setattr(payment_service, "sleep", sleep)
    monkeypatch.setattr(payment_service, "random", lambda: draw)
    gateway: PaymentService = payment_service.SimulatedPaymentService()

    outcome = asyncio.run(
        gateway.charge(
            payment_id=uuid4(), amount=Decimal("12.34"), currency=Currency.EUR
        )
    )

    assert outcome is expected
    delay.assert_called_once_with(2, 5)
    sleep.assert_awaited_once_with(3.25)
