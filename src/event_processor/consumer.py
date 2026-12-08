import asyncio
import logging
import os
from functools import partial
from typing import Literal
from uuid import UUID

import httpx
from faststream import AckPolicy, FastStream
from faststream.rabbit import Channel, RabbitBroker, RabbitMessage, RabbitQueue
from pamqp.commands import Basic
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from event_processor.application.process_payment import ProcessPayment
from event_processor.infra.broker.rabbit import EXCHANGE, QUEUE, PublishNotConfirmed
from event_processor.infra.payment_service import SimulatedPaymentService
from event_processor.infra.webhook import send_webhook
from payments.infrastructure.storage.payments import PostgresPaymentStorage

logger = logging.getLogger(__name__)
DEAD_LETTER_QUEUE = RabbitQueue("payments.new.dlq", durable=True)


class PaymentEventBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID


class PaymentEnvelope(BaseModel):
    message_id: UUID
    type: Literal["payments.new"]
    content_type: Literal["application/json"]


def register_handler(broker: RabbitBroker, processor: ProcessPayment) -> None:
    # Let the handler apply the same poison-message policy to invalid JSON.
    @broker.subscriber(
        QUEUE,
        EXCHANGE,
        decoder=lambda msg: msg.body,
        ack_policy=AckPolicy.NACK_ON_ERROR,
        no_reply=True,
    )
    async def consume(message: RabbitMessage) -> None:
        raw = message.raw_message
        for attempt in range(1, 4):
            try:
                PaymentEnvelope.model_validate(raw, from_attributes=True)
                event = PaymentEventBody.model_validate_json(raw.body)
                await processor.execute(event.payment_id)
                return
            except Exception:
                logger.exception(
                    "Payment event %s failed on attempt %s", raw.message_id, attempt
                )
                if attempt < 3:
                    await asyncio.sleep(2 ** (attempt - 1))

        # Keep the source delivery unacknowledged until RabbitMQ confirms the copy.
        await broker.declare_queue(DEAD_LETTER_QUEUE)
        confirmation = await broker.publish(
            raw.body,
            queue=DEAD_LETTER_QUEUE,
            persist=True,
            mandatory=True,
            message_id=raw.message_id,
            message_type=raw.type,
            content_type=raw.content_type,
            headers=raw.headers,
            timestamp=raw.timestamp,
            timeout=5,
        )
        if not isinstance(confirmation, Basic.Ack):
            raise PublishNotConfirmed("Dead-letter publication was not confirmed")


async def run() -> None:
    engine = create_async_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    broker = RabbitBroker(
        os.environ["RABBITMQ_URL"],
        default_channel=Channel(
            prefetch_count=1,
            publisher_confirms=True,
            on_return_raises=True,
        ),
    )
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            register_handler(
                broker,
                ProcessPayment(
                    PostgresPaymentStorage(async_sessionmaker(engine)),
                    SimulatedPaymentService(),
                    partial(send_webhook, client),
                ),
            )
            await FastStream(broker).run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())
