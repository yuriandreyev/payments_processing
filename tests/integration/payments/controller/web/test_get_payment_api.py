import asyncio
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bootstrap.main import create_app
from payments.infrastructure.storage.payments import PaymentRow

HEADERS = {"X-API-Key": "test-key", "Content-Type": "application/json"}
URL = "/api/v1/payments"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    database_url = os.getenv("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL endpoint tests")
    monkeypatch.setenv("API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setenv("DATABASE_URL", database_url)
    with TestClient(create_app()) as client:
        yield client


def test_get_returns_stored_payment_details(client: TestClient) -> None:
    payment_id = uuid4()
    now = datetime.now(UTC)
    row = PaymentRow(
        id=payment_id,
        amount=Decimal("9999999999999999.90"),
        currency="USD",
        description="Order",
        metadata_={"order": 123},
        status="succeeded",
        idempotency_key=str(payment_id),
        webhook_url="https://example.com/webhook",
        created_at=now,
        processed_at=now,
        webhook_sent_at=now,
    )

    async def verify() -> None:
        engine = create_async_engine(os.environ["TEST_DATABASE_URL"])
        sessions = async_sessionmaker(engine)
        try:
            async with sessions.begin() as session:
                session.add(row)
            try:
                response = client.get(f"{URL}/{payment_id}", headers=HEADERS)
                assert response.status_code == 200
                timestamp = now.isoformat().replace("+00:00", "Z")
                assert response.json() == {
                    "payment_id": str(payment_id),
                    "amount": "9999999999999999.90",
                    "currency": "USD",
                    "description": "Order",
                    "metadata": {"order": 123},
                    "status": "succeeded",
                    "idempotency_key": str(payment_id),
                    "webhook_url": "https://example.com/webhook",
                    "created_at": timestamp,
                    "processed_at": timestamp,
                    "webhook_sent_at": timestamp,
                }
            finally:
                async with sessions.begin() as session:
                    await session.delete(row)
        finally:
            await engine.dispose()

    asyncio.run(verify())


def test_unknown_payment(client: TestClient) -> None:
    assert client.get(f"{URL}/{uuid4()}", headers=HEADERS).status_code == 404


def test_malformed_uuid(client: TestClient) -> None:
    assert client.get(f"{URL}/invalid", headers=HEADERS).status_code == 422
