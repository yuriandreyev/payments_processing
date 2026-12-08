import asyncio
import os
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from payments.infrastructure.storage.outbox import OutboxRow
from payments.infrastructure.storage.payments import PaymentRow


def test_compose_api_publisher_and_consumer() -> None:
    """Run against an isolated, already started Compose stack."""
    base_url = os.getenv("TEST_COMPOSE_API_URL")
    if not base_url:
        pytest.skip("Set TEST_COMPOSE_API_URL to run the Compose smoke test")
    headers = {"X-API-Key": os.environ["API_KEY"], "Content-Type": "application/json"}
    with httpx.Client(base_url=base_url, headers=headers) as client:
        response = client.post(
            "/api/v1/payments",
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "amount": "1.23",
                "currency": "EUR",
                "description": "Compose smoke test",
                "webhook_url": "http://receiver/webhook",
            },
        )
        assert response.status_code == 202
        payment_id = UUID(response.json()["payment_id"])
        assert client.get(f"/api/v1/payments/{payment_id}").json()["amount"] == "1.23"

    async def wait_for_processing() -> None:
        engine = create_async_engine(os.environ["TEST_COMPOSE_DATABASE_URL"])
        sessions = async_sessionmaker(engine)
        try:
            async with asyncio.timeout(30):
                async with sessions() as session:
                    while (
                        await session.scalar(
                            select(PaymentRow.processed_at)
                            .join(OutboxRow)
                            .where(
                                OutboxRow.published_at.is_not(None),
                                PaymentRow.status.in_(("failed", "succeeded")),
                                OutboxRow.payment_id == payment_id,
                                OutboxRow.event_type == "payments.new",
                            )
                        )
                        is None
                    ):
                        await asyncio.sleep(0.25)
        finally:
            await engine.dispose()

    asyncio.run(wait_for_processing())
