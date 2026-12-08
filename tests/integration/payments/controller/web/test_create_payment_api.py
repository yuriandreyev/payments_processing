from collections.abc import Iterator
from datetime import datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from bootstrap.main import create_app
from payments.application.use_cases.create_payment import CreatePayment
from payments.domain.entities import OutboxEvent, Payment
from payments.domain.exceptions import IdempotencyConflict

URL = "/api/v1/payments"
HEADERS = {"X-API-Key": "test-key", "Idempotency-Key": "order-123-payment"}
BODY = {
    "amount": "125.50",
    "currency": "RUB",
    "description": "Demo payment",
    "webhook_url": "http://webhook-receiver:8080/webhook",
}


class MemoryStorage:
    def __init__(self) -> None:
        self.payments: dict[str, Payment] = {}

    async def create_with_event(self, payment: Payment, event: OutboxEvent) -> Payment:
        existing = self.payments.setdefault(payment.idempotency_key, payment)
        if existing.amount != payment.amount:
            raise IdempotencyConflict(
                "Idempotency key already used for a different payment"
            )
        return existing


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://localhost/payments")
    app = create_app()
    app.state.create_payment = CreatePayment(MemoryStorage())

    @app.get("/test-route")
    async def test_route() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(app) as client:
        yield client


def test_accepts_payment_and_replays_response(client: TestClient) -> None:
    response = client.post(URL, json=BODY, headers=HEADERS)
    assert response.status_code == 202
    data = response.json()
    assert set(data) == {"payment_id", "status", "created_at"}
    assert UUID(data["payment_id"])
    assert data["status"] == "pending"
    assert datetime.fromisoformat(data["created_at"]).tzinfo is not None
    assert client.post(URL, json=BODY, headers=HEADERS).json() == data


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "incorrect"}])
def test_requires_api_key(client: TestClient, headers: dict[str, str]) -> None:
    assert client.post(URL, json=BODY, headers=headers).status_code == 401


@pytest.mark.parametrize(
    "field,value",
    [
        ("amount", "NaN"),
        ("amount", "10000000000000000"),
        ("amount", "1.001"),
        ("amount", "0"),
        ("amount", "-1"),
        ("currency", "GBP"),
        ("description", "  "),
        ("webhook_url", "ftp://receiver/path"),
        ("webhook_url", "relative/path"),
    ],
)
def test_rejects_invalid_field(client: TestClient, field: str, value: str) -> None:
    assert (
        client.post(URL, json={**BODY, field: value}, headers=HEADERS).status_code
        == 422
    )


@pytest.mark.parametrize("key", [None, "  ", "k" * 256])
def test_requires_bounded_idempotency_key(client: TestClient, key: str | None) -> None:
    headers = {"X-API-Key": HEADERS["X-API-Key"]}
    if key is not None:
        headers["Idempotency-Key"] = key
    assert client.post(URL, json=BODY, headers=headers).status_code == 422


def test_requires_json(client: TestClient) -> None:
    assert client.post(URL, content=b"{}", headers=HEADERS).status_code == 415


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_documentation_disabled(client: TestClient, path: str) -> None:
    assert (
        client.get(
            path, headers={**HEADERS, "Content-Type": "application/json"}
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({}, 401),
        ({"X-API-Key": "wrong", "Content-Type": "text/plain"}, 401),
        ({"X-API-Key": "test-key"}, 415),
        ({"X-API-Key": "test-key", "Content-Type": "text/plain"}, 415),
        (
            {
                "X-API-Key": "test-key",
                "Content-Type": "application/json; charset=utf-8",
            },
            200,
        ),
    ],
)
def test_other_routes_inherit_request_requirements(
    client: TestClient, headers: dict[str, str], expected: int
) -> None:
    assert client.get("/test-route", headers=headers).status_code == expected


def test_fractional_json_number_requires_decimal_string(client: TestClient) -> None:
    assert (
        client.post(URL, json={**BODY, "amount": 1.25}, headers=HEADERS).status_code
        == 422
    )


def test_reused_key_with_changed_request_returns_conflict(client: TestClient) -> None:
    assert client.post(URL, json=BODY, headers=HEADERS).status_code == 202
    assert (
        client.post(URL, json={**BODY, "amount": "1.00"}, headers=HEADERS).status_code
        == 409
    )
