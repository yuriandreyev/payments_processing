from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from payments.infrastructure.storage.outbox import OutboxRow
from payments.infrastructure.storage.payments import PaymentRow

pytestmark = pytest.mark.anyio


@pytest.fixture
async def session(
    sessions: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    async with sessions() as session:
        yield session


@pytest.fixture
async def payment_id(session: AsyncSession) -> UUID:
    payment_id = uuid4()
    session.add(
        PaymentRow(
            id=payment_id,
            amount=Decimal("1.00"),
            currency="USD",
            description="Order",
            status="pending",
            idempotency_key=str(payment_id),
            webhook_url="https://example.com",
            created_at=datetime.now(UTC),
        )
    )
    await session.flush()
    return payment_id


def new_event(payment_id: UUID) -> OutboxRow:
    return OutboxRow(
        id=uuid4(),
        payment_id=payment_id,
        event_type="payments.new",
        payload={"payment_id": str(payment_id)},
        created_at=datetime.now(UTC),
    )


async def test_published_event_remains_available(
    session: AsyncSession, payment_id: UUID
) -> None:
    event = new_event(payment_id)
    session.add(event)
    await session.flush()
    assert event.published_at is None
    published_at = datetime.now(UTC)
    event.published_at = published_at
    await session.flush()
    await session.refresh(event)
    assert event.published_at == published_at
    assert event.payload == {"payment_id": str(payment_id)}


async def test_duplicate_payment_event_rejected(
    session: AsyncSession, payment_id: UUID
) -> None:
    session.add_all([new_event(payment_id), new_event(payment_id)])
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_unknown_payment_rejected(session: AsyncSession) -> None:
    session.add(new_event(uuid4()))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_unpublished_index(session: AsyncSession) -> None:
    connection = await session.connection()
    indexes = await connection.run_sync(
        lambda conn: inspect(conn).get_indexes("outbox")
    )
    index = next(index for index in indexes if index["name"] == "ix_outbox_unpublished")
    assert index["column_names"] == ["created_at", "id"]
    assert (
        index["dialect_options"]["postgresql_where"].strip("()")
        == "published_at IS NULL"
    )
