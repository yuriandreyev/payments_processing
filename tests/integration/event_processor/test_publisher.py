import asyncio
import json
import os
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from functools import partial
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from aio_pika import DeliveryMode
from aio_pika.exceptions import DeliveryError
from pamqp.commands import Basic
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.schema import CreateSchema, DropSchema

from event_processor.application.ports.broker import Broker
from event_processor.infra.broker.rabbit import (
    QUEUE,
    PublishNotConfirmed,
    RabbitPublisher,
)
from event_processor.outbox import publish_batch
from payments.application.ports.storage import OutboxStorage
from payments.domain.entities import OutboxEvent, Payment
from payments.domain.enums import Currency
from payments.infrastructure.storage import Base
from payments.infrastructure.storage.outbox import OutboxRow, PostgresOutboxStorage
from payments.infrastructure.storage.payments import PostgresPaymentStorage

pytestmark = pytest.mark.anyio
type Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
async def sessions() -> AsyncIterator[Sessions]:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL for outbox integration tests")
    schema = "publisher_" + uuid4().hex
    engine = create_async_engine(
        url, execution_options={"schema_translate_map": {None: schema}}
    )
    async with engine.begin() as connection:
        await connection.execute(CreateSchema(schema))
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(engine)
    finally:
        async with engine.begin() as connection:
            await connection.execute(DropSchema(schema, cascade=True))
        await engine.dispose()


@pytest.fixture
def outbox(sessions: Sessions) -> PostgresOutboxStorage:
    return PostgresOutboxStorage(sessions)


@pytest.fixture
async def event_id(sessions: Sessions) -> UUID:
    payment = Payment(
        amount=Decimal("1.00"),
        currency=Currency.USD,
        description="order",
        idempotency_key=str(uuid4()),
        webhook_url="https://example.com",
    )
    event = OutboxEvent.payment_created(payment)
    await PostgresPaymentStorage(sessions).create_with_event(payment, event)
    return event.id


@pytest.fixture
async def rabbit() -> AsyncIterator[RabbitPublisher]:
    url = os.getenv("TEST_RABBITMQ_URL")
    if not url:
        pytest.skip("Set TEST_RABBITMQ_URL to an isolated broker")
    publisher = RabbitPublisher(url, 3)
    await publisher.connect()
    try:
        yield publisher
    finally:
        await publisher.close()


async def publication_time(sessions: Sessions, event_id: UUID) -> datetime | None:
    async with sessions() as session:
        event = await session.get(OutboxRow, event_id)
        assert event is not None
        return event.published_at


async def test_confirmed_publish_replays_after_crash_with_same_id(
    sessions: Sessions, outbox: OutboxStorage, event_id: UUID, rabbit: RabbitPublisher
) -> None:
    async def crash_after_confirm(event: OutboxEvent) -> None:
        await rabbit.publish(event)
        raise RuntimeError("simulated crash")

    with pytest.raises(RuntimeError, match="simulated crash"):
        await publish_batch(
            outbox, AsyncMock(spec=Broker, publish=crash_after_confirm), 1, 3
        )
    assert await publication_time(sessions, event_id) is None
    assert await publish_batch(outbox, rabbit, 1, 3) == 1
    assert await publication_time(sessions, event_id) is not None
    queue = await rabbit.broker.declare_queue(QUEUE)
    for _ in range(2):
        message = await queue.get(timeout=3)
        assert message is not None
        async with message.process():
            assert message.message_id == str(event_id)
            assert message.delivery_mode == DeliveryMode.PERSISTENT
            assert message.routing_key == "payments.new"
            assert "payment_id" in json.loads(message.body)


async def test_unroutable_return_rolls_back(
    sessions: Sessions, outbox: OutboxStorage, event_id: UUID, rabbit: RabbitPublisher
) -> None:
    async with sessions.begin() as session:
        row = await session.get(OutboxRow, event_id)
        assert row is not None
        row.event_type = "unbound." + uuid4().hex
    with pytest.raises(DeliveryError):
        await publish_batch(outbox, rabbit, 1, 3)
    assert await publication_time(sessions, event_id) is None


async def test_negative_confirmation_rolls_back(
    sessions: Sessions,
    outbox: OutboxStorage,
    event_id: UUID,
    rabbit: RabbitPublisher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rabbit.broker, "publish", AsyncMock(return_value=Basic.Nack()))
    with pytest.raises(PublishNotConfirmed):
        await publish_batch(outbox, rabbit, 1, 3)
    assert await publication_time(sessions, event_id) is None


async def test_timeout_rolls_back(
    sessions: Sessions, outbox: OutboxStorage, event_id: UUID
) -> None:
    async def stalled(event: OutboxEvent) -> None:
        await asyncio.Event().wait()

    with pytest.raises(TimeoutError):
        await publish_batch(outbox, AsyncMock(spec=Broker, publish=stalled), 1, 0.05)
    assert await publication_time(sessions, event_id) is None


async def test_failed_second_publish_leaves_whole_batch_pending(
    sessions: Sessions, outbox: OutboxStorage, event_id: UUID
) -> None:
    payment = Payment(
        amount=Decimal("2.00"),
        currency=Currency.USD,
        description="second order",
        idempotency_key=str(uuid4()),
        webhook_url="https://example.com",
    )
    second = OutboxEvent.payment_created(payment)
    await PostgresPaymentStorage(sessions).create_with_event(payment, second)
    seen: list[UUID] = []

    async def fail_on_second(event: OutboxEvent) -> None:
        seen.append(event.id)
        if event.id == second.id:
            raise RuntimeError("second publish failed")

    with pytest.raises(RuntimeError, match="second publish failed"):
        await publish_batch(
            outbox, AsyncMock(spec=Broker, publish=fail_on_second), 2, 3
        )
    assert seen == [event_id, second.id]
    assert await publication_time(sessions, event_id) is None
    assert await publication_time(sessions, second.id) is None

    assert await publish_batch(outbox, AsyncMock(spec=Broker), 1, 3) == 1
    assert await publication_time(sessions, event_id) is not None
    assert await publication_time(sessions, second.id) is None


async def test_second_poller_skips_locked_row(
    outbox: OutboxStorage, event_id: UUID
) -> None:
    selected, release = asyncio.Event(), asyncio.Event()

    async def hold(event: OutboxEvent) -> None:
        selected.set()
        await release.wait()

    first = asyncio.create_task(
        publish_batch(outbox, AsyncMock(spec=Broker, publish=hold), 1, 3)
    )
    try:
        await asyncio.wait_for(selected.wait(), 3)
        other = AsyncMock(spec=Broker)
        assert await publish_batch(outbox, other, 1, 3) == 0
        other.publish.assert_not_awaited()
    finally:
        release.set()
        await first


async def test_worker_retries_disconnect_then_waits_when_idle(
    sessions: Sessions,
    outbox: OutboxStorage,
    event_id: UUID,
    rabbit: RabbitPublisher,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from event_processor import __main__ as worker

    attempts: list[float] = []
    empty_polls: list[float] = []
    finished = asyncio.Event()
    loop = asyncio.get_running_loop()
    real_publish = RabbitPublisher.publish

    async def disconnect_once(publisher: RabbitPublisher, row: OutboxEvent) -> None:
        attempts.append(loop.time())
        if len(attempts) == 1:
            raise ConnectionError("simulated broker disconnect")
        assert await publication_time(sessions, event_id) is None
        await real_publish(publisher, row)

    async def observe_batch(
        storage: OutboxStorage,
        broker: Broker,
        batch_size: int,
        timeout: float,
    ) -> int:
        count = await publish_batch(storage, broker, batch_size, timeout)
        if count == 0:
            empty_polls.append(loop.time())
            if len(empty_polls) == 2:
                finished.set()
        return count

    monkeypatch.setattr(RabbitPublisher, "publish", disconnect_once)
    monkeypatch.setattr(worker, "publish_batch", observe_batch)
    task = asyncio.create_task(
        worker.poll_forever(
            outbox,
            partial(RabbitPublisher, os.environ["TEST_RABBITMQ_URL"], 3),
            1,
            3,
            0.1,
            0.1,
        )
    )
    try:
        await asyncio.wait_for(finished.wait(), 6)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert attempts[1] - attempts[0] >= 0.09
    assert empty_polls[1] - empty_polls[0] >= 0.09
    assert await publication_time(sessions, event_id) is not None
    queue = await rabbit.broker.declare_queue(QUEUE)
    message = await queue.get(timeout=3)
    assert message is not None
    async with message.process():
        assert message.message_id == str(event_id)
