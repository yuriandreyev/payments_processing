from faststream.rabbit import Channel, RabbitBroker, RabbitExchange, RabbitQueue
from pamqp.commands import Basic

from payments.domain.entities import OutboxEvent

EXCHANGE = RabbitExchange("payments", durable=True)
QUEUE = RabbitQueue("payments.new", durable=True)


class PublishNotConfirmed(RuntimeError):
    pass


class RabbitPublisher:
    def __init__(self, url: str, timeout: float) -> None:
        self.timeout = timeout
        self.broker = RabbitBroker(
            url,
            timeout=timeout,
            default_channel=Channel(publisher_confirms=True, on_return_raises=True),
        )

    async def connect(self) -> None:
        await self.broker.connect()
        exchange = await self.broker.declare_exchange(EXCHANGE)
        queue = await self.broker.declare_queue(QUEUE)
        await queue.bind(exchange, routing_key=QUEUE.name)

    async def close(self) -> None:
        await self.broker.stop()

    async def publish(self, event: OutboxEvent) -> None:
        confirmation = await self.broker.publish(
            event.payload,
            exchange=EXCHANGE,
            routing_key=event.event_type,
            persist=True,
            mandatory=True,
            timeout=self.timeout,
            message_id=str(event.id),
            message_type=event.event_type,
            timestamp=event.created_at,
            content_type="application/json",
        )
        if not isinstance(confirmation, Basic.Ack):
            raise PublishNotConfirmed(
                f"RabbitMQ did not confirm outbox event {event.id}"
            )
