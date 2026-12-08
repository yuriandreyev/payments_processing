from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import AnyHttpUrl, BaseModel, Field, StringConstraints

from payments.application.use_cases.create_payment import CreatePayment
from payments.domain.entities import JsonValue
from payments.domain.enums import Currency, PaymentStatus

router = APIRouter()


class CreatePaymentBody(BaseModel):
    amount: Annotated[Decimal, Field(gt=0, allow_inf_nan=False)]
    currency: Currency
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    webhook_url: AnyHttpUrl


class PaymentAccepted(BaseModel):
    payment_id: UUID
    status: PaymentStatus
    created_at: datetime


def get_create_payment(request: Request) -> CreatePayment:
    return request.app.state.create_payment


@router.post("/api/v1/payments", status_code=202)
async def create_payment(
    body: CreatePaymentBody,
    idempotency_key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=255, pattern=r"\S"),
    ],
    use_case: Annotated[CreatePayment, Depends(get_create_payment)],
) -> PaymentAccepted:
    payment = await use_case.execute(
        amount=body.amount,
        currency=body.currency,
        description=body.description,
        metadata=body.metadata,
        webhook_url=str(body.webhook_url),
        idempotency_key=idempotency_key,
    )
    return PaymentAccepted(
        payment_id=payment.id, status=payment.status, created_at=payment.created_at
    )
