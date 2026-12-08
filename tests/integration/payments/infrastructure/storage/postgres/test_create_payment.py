import asyncio
import os
from collections.abc import AsyncIterator
from decimal import Decimal
from functools import partial
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from payments.application.use_cases.create_payment import CreatePayment
from payments.domain.enums import Currency, PaymentStatus
from payments.infrastructure.storage.postgres import PaymentRow, PostgresPaymentStorage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to a migrated PostgreSQL test database")

    engine = create_async_engine(database_url)
    try:
        yield async_sessionmaker(engine)
    finally:
        await engine.dispose()


@pytest.fixture
async def payment_key(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[str]:
    key = f"test-payment-{uuid4()}"
    yield key

    async with sessions.begin() as session:
        rows = await session.scalars(
            select(PaymentRow).where(PaymentRow.idempotency_key == key)
        )
        for row in rows:
            await session.delete(row)


async def test_create_payment_commits_a_pending_row(
    sessions: async_sessionmaker[AsyncSession], payment_key: str
) -> None:
    use_case = CreatePayment(PostgresPaymentStorage(sessions))
    payment = await use_case.execute(
        amount=Decimal("9999999999999999.99"),
        currency=Currency.EUR,
        description="Order payment",
        idempotency_key=payment_key,
        webhook_url="https://example.com/payments",
        metadata={"order": {"items": ["sku-1", 2]}},
    )

    async with sessions() as session:
        row = await session.get(PaymentRow, payment.id)

    assert row is not None
    assert row.amount == payment.amount
    assert row.currency == Currency.EUR.value
    assert row.description == payment.description
    assert row.idempotency_key == payment_key
    assert row.webhook_url == payment.webhook_url
    assert row.metadata_ == payment.metadata
    assert row.status == PaymentStatus.PENDING.value
    assert row.created_at == payment.created_at
    assert row.webhook_sent_at is None
    assert row.processed_at is None


async def test_create_payment_returns_original_payment_for_duplicate_key(
    sessions: async_sessionmaker[AsyncSession], payment_key: str
) -> None:
    use_case = CreatePayment(PostgresPaymentStorage(sessions))
    create_order_payment = partial(
        use_case.execute,
        amount=Decimal("10.00"),
        currency=Currency.EUR,
        description="Order payment",
        idempotency_key=payment_key,
        webhook_url="https://example.com/payments",
    )
    original = await create_order_payment()

    repeated = await create_order_payment(amount=Decimal("20.00"))

    assert repeated == original


async def test_concurrent_creates_return_the_same_payment(
    sessions: async_sessionmaker[AsyncSession], payment_key: str
) -> None:
    use_case = CreatePayment(PostgresPaymentStorage(sessions))
    create_order_payment = partial(
        use_case.execute,
        amount=Decimal("10.00"),
        currency=Currency.EUR,
        description="Order payment",
        idempotency_key=payment_key,
        webhook_url="https://example.com/payments",
    )

    first, second = await asyncio.gather(create_order_payment(), create_order_payment())

    assert first == second


async def test_database_defaults_metadata_to_empty_object(
    sessions: async_sessionmaker[AsyncSession], payment_key: str
) -> None:
    from datetime import UTC, datetime

    row = PaymentRow(
        id=uuid4(),
        amount=Decimal("0.01"),
        currency="USD",
        description="Test",
        status="pending",
        idempotency_key=payment_key,
        webhook_url="https://example.com",
        created_at=datetime.now(UTC),
    )
    async with sessions.begin() as session:
        session.add(row)
        await session.flush()
        await session.refresh(row)
        assert row.metadata_ == {}
