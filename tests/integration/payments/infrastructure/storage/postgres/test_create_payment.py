import asyncio
from collections.abc import AsyncIterator
from decimal import Decimal
from functools import partial
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.application.use_cases.create_payment import CreatePayment
from payments.domain.entities import OutboxEvent, Payment
from payments.domain.enums import Currency, PaymentStatus
from payments.domain.exceptions import IdempotencyConflict
from payments.infrastructure.storage.outbox import OutboxRow
from payments.infrastructure.storage.payments import (
    PaymentRow,
    PostgresPaymentStorage,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def payment_key(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[str]:
    key = f"test-payment-{uuid4()}"
    yield key

    async with sessions.begin() as session:
        rows = await session.scalars(
            select(PaymentRow).where(PaymentRow.idempotency_key == key)
        )
        for row in rows:
            await session.execute(
                delete(OutboxRow).where(OutboxRow.payment_id == row.id)
            )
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

    repeated = await create_order_payment()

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
    async with sessions() as session:
        events = await session.scalars(
            select(OutboxRow).where(OutboxRow.payment_id == first.id)
        )
        event = events.one()
        assert event.event_type == "payments.new"
        assert event.payload == {"payment_id": str(first.id)}
        assert event.published_at is None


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


async def test_outbox_insert_failure_rolls_back_payment(
    sessions: async_sessionmaker[AsyncSession], payment_key: str
) -> None:
    payment = Payment(
        amount=Decimal("1.00"),
        currency=Currency.USD,
        description="Order",
        idempotency_key=payment_key,
        webhook_url="https://example.com",
    )
    event = OutboxEvent.payment_created(payment)
    event.payment_id = uuid4()
    with pytest.raises(IntegrityError):
        await PostgresPaymentStorage(sessions).create_with_event(payment, event)
    async with sessions() as session:
        assert await session.get(PaymentRow, payment.id) is None
        assert await session.get(OutboxRow, event.id) is None


async def test_metadata_mismatch_rejects_conflicting_request(
    sessions: async_sessionmaker[AsyncSession], payment_key: str
) -> None:
    create = partial(
        CreatePayment(PostgresPaymentStorage(sessions)).execute,
        amount=Decimal("1.00"),
        currency=Currency.USD,
        description="Order",
        idempotency_key=payment_key,
        webhook_url="https://example.com",
    )
    original = await create(metadata={"value": True})
    with pytest.raises(IdempotencyConflict):
        await create(metadata={"value": 1})
    assert await create(metadata={"value": True}) == original
