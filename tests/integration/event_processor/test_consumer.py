import asyncio
import json
import os
from datetime import datetime
from decimal import Decimal
from functools import partial
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from faststream.rabbit import Channel, RabbitBroker
from sqlalchemy import event
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from event_processor.application.ports.payment_service import PaymentService
from event_processor.application.process_payment import ProcessPayment
from event_processor.consumer import DEAD_LETTER_QUEUE, register_handler
from event_processor.infra.broker.rabbit import EXCHANGE, QUEUE
from event_processor.infra.webhook import send_webhook
from payments.domain.entities import OutboxEvent, Payment
from payments.domain.enums import Currency, PaymentStatus
from payments.infrastructure.storage.payments import PaymentRow, PostgresPaymentStorage

pytestmark = pytest.mark.anyio
type Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
def storage(sessions: Sessions) -> PostgresPaymentStorage:
    return PostgresPaymentStorage(sessions)


@pytest.fixture
async def payment(storage: PostgresPaymentStorage) -> Payment:
    payment = Payment(
        amount=Decimal("12.34"),
        currency=Currency.EUR,
        description="order",
        idempotency_key=str(uuid4()),
        webhook_url="http://receiver/webhook",
    )
    return await storage.create_with_event(
        payment, OutboxEvent.payment_created(payment)
    )


@pytest.mark.parametrize("outcome", [PaymentStatus.FAILED, PaymentStatus.SUCCEEDED])
async def test_redelivery_resumes_after_committed_result(
    storage: PostgresPaymentStorage, payment: Payment, outcome: PaymentStatus
) -> None:
    gateway = AsyncMock(spec=PaymentService)
    gateway.charge.return_value = outcome
    observed = []

    async def receive(request: httpx.Request) -> httpx.Response:
        stored = await storage.get_by_id(payment.id)
        assert stored is not None and stored.status is outcome
        payload = json.loads(request.content)
        assert request.method == "POST" and str(request.url) == payment.webhook_url
        assert payload["payment_id"] == str(payment.id)
        assert payload["amount"] == "12.34" and payload["currency"] == "EUR"
        assert payload["status"] == outcome.value
        assert stored.processed_at == datetime.fromisoformat(payload["processed_at"])
        observed.append(stored.processed_at)
        return httpx.Response(503 if len(observed) == 1 else 204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
        processor = ProcessPayment(storage, gateway, partial(send_webhook, client))
        with pytest.raises(httpx.HTTPStatusError):
            await processor.execute(payment.id)
        await processor.execute(payment.id)
        await processor.execute(payment.id)
    assert len(observed) == 2 and observed[0] == observed[1]
    stored = await storage.get_by_id(payment.id)
    assert stored is not None and stored.webhook_sent_at is not None
    assert stored.processed_at == observed[0]
    gateway.charge.assert_awaited_once_with(
        payment_id=payment.id, amount=payment.amount, currency=payment.currency
    )


async def test_concurrent_deliveries_hold_payment_lock(
    storage: PostgresPaymentStorage, sessions: Sessions, payment: Payment
) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def charge(**kwargs: object) -> PaymentStatus:
        started.set()
        await release.wait()
        return PaymentStatus.SUCCEEDED

    gateway = AsyncMock(spec=PaymentService)
    gateway.charge.side_effect = charge
    notify = AsyncMock()
    processor = ProcessPayment(storage, gateway, notify)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(processor.execute(payment.id))
        await started.wait()
        tasks.create_task(processor.execute(payment.id))
        async with sessions.begin() as session:
            with pytest.raises(DBAPIError) as exc:
                await session.get(
                    PaymentRow, payment.id, with_for_update={"nowait": True}
                )
            assert getattr(exc.value.orig, "sqlstate", None) == "55P03"
        release.set()
    gateway.charge.assert_awaited_once()
    notify.assert_awaited_once()


async def test_crash_before_commit_rolls_back_transition(
    storage: PostgresPaymentStorage, payment: Payment
) -> None:
    def interrupt_after_update(*args: object) -> None:
        raise asyncio.CancelledError()

    gateway = AsyncMock(spec=PaymentService)
    gateway.charge.return_value = PaymentStatus.SUCCEEDED
    notify = AsyncMock()
    processor = ProcessPayment(storage, gateway, notify)
    event.listen(PaymentRow, "after_update", interrupt_after_update)
    try:
        with pytest.raises(asyncio.CancelledError):
            await processor.execute(payment.id)
    finally:
        event.remove(PaymentRow, "after_update", interrupt_after_update)
    stored = await storage.get_by_id(payment.id)
    assert stored is not None and stored.status is PaymentStatus.PENDING
    assert stored.processed_at is None
    notify.assert_not_awaited()
    await processor.execute(payment.id)
    notify.assert_awaited_once()


async def test_broker_dead_letters_poison_then_processes_valid_event(
    storage: PostgresPaymentStorage, payment: Payment
) -> None:
    url = os.getenv("TEST_RABBITMQ_URL")
    if not url:
        pytest.skip("Set TEST_RABBITMQ_URL to an isolated broker")
    broker = RabbitBroker(
        url, default_channel=Channel(prefetch_count=1, on_return_raises=True)
    )
    gateway = AsyncMock(spec=PaymentService)
    gateway.charge.return_value = PaymentStatus.FAILED
    notified = asyncio.Event()

    async def notify(result: Payment) -> None:
        assert result.status is PaymentStatus.FAILED
        notified.set()

    register_handler(broker, ProcessPayment(storage, gateway, notify))
    async with broker:
        dlq = await broker.declare_queue(DEAD_LETTER_QUEUE)
        await broker.start()
        valid = OutboxEvent.payment_created(payment)
        poison = [
            (b"broken JSON", str(uuid4()), QUEUE.name),
            (b"{}", str(uuid4()), QUEUE.name),
            (valid.payload, "bad-id", QUEUE.name),
            (valid.payload, str(uuid4()), "unexpected"),
            ({"payment_id": str(uuid4())}, str(uuid4()), QUEUE.name),
        ]
        for body, message_id, kind in poison:
            await broker.publish(
                body,
                exchange=EXCHANGE,
                routing_key=QUEUE.name,
                message_id=message_id,
                message_type=kind,
                content_type="application/json",
            )
        await broker.publish(
            valid.payload,
            exchange=EXCHANGE,
            routing_key=QUEUE.name,
            message_id=str(valid.id),
            message_type=QUEUE.name,
        )
        await asyncio.wait_for(notified.wait(), 30)
        for _, message_id, _ in poison:
            dead = await dlq.get(timeout=3)
            assert dead is not None
            async with dead.process():
                assert dead.message_id == message_id
        gateway.charge.assert_awaited_once()
