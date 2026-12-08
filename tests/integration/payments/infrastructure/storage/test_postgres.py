import os
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from payments.application.use_cases.create_payment import create_payment
from payments.domain.enums import Currency, PaymentStatus
from payments.infrastructure.storage.postgres import PaymentRow, PostgresPaymentStorage


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_create_payment_commits_a_pending_row() -> None:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to a migrated PostgreSQL test database")

    engine = create_async_engine(database_url)
    sessions = async_sessionmaker(engine)
    storage = PostgresPaymentStorage(sessions)
    key = f"test-payment-{uuid4()}"
    try:
        payment = await create_payment(
            storage,
            amount=Decimal("12.3456789"),
            currency=Currency.EUR,
            description="Order payment",
            idempotency_key=key,
            webhook_url="https://example.com/payments",
            metadata={"order": {"items": ["sku-1", 2]}},
        )
        try:
            with pytest.raises(IntegrityError):
                await create_payment(
                    storage,
                    amount=payment.amount,
                    currency=payment.currency,
                    description=payment.description,
                    idempotency_key=key,
                    webhook_url=payment.webhook_url,
                )

            async with sessions() as session:
                row = await session.get(PaymentRow, payment.id)
                assert row is not None
                assert row.amount == payment.amount
                assert row.currency == Currency.EUR.value
                assert row.description == payment.description
                assert row.idempotency_key == key
                assert row.webhook_url == payment.webhook_url
                assert row.payment_metadata == payment.metadata
                assert row.status == PaymentStatus.PENDING.value
                assert row.created_at == payment.created_at
                assert row.processed_at is None
        finally:
            async with sessions.begin() as session:
                row = await session.get(PaymentRow, payment.id)
                if row is not None:
                    await session.delete(row)
    finally:
        await engine.dispose()
