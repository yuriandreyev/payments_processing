from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BaseModel,
    BeforeValidator,
    Field,
    StringConstraints,
)

from payments.application.use_cases.create_payment import CreatePayment
from payments.application.use_cases.get_payment import GetPayment
from payments.domain.entities import JsonValue, validate_amount
from payments.domain.enums import Currency, PaymentStatus
from payments.domain.exceptions import IdempotencyConflict, InvalidPaymentAmount

router = APIRouter()


def exact_amount_input(value: object) -> object:
    if isinstance(value, float):
        raise InvalidPaymentAmount("Send fractional amounts as decimal strings")
    return value


class CreatePaymentBody(BaseModel):
    amount: Annotated[
        Decimal,
        Field(gt=0, allow_inf_nan=False),
        AfterValidator(validate_amount),
        BeforeValidator(exact_amount_input),
    ]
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
    try:
        payment = await use_case.execute(
            amount=body.amount,
            currency=body.currency,
            description=body.description,
            metadata=body.metadata,
            webhook_url=str(body.webhook_url),
            idempotency_key=idempotency_key,
        )
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return PaymentAccepted(
        payment_id=payment.id, status=payment.status, created_at=payment.created_at
    )


class PaymentDetails(PaymentAccepted):
    payment_id: UUID = Field(validation_alias="id")
    amount: Decimal
    currency: Currency
    description: str
    metadata: dict[str, JsonValue]
    idempotency_key: str
    webhook_url: str
    processed_at: datetime | None
    webhook_sent_at: datetime | None


def get_payment_reader(request: Request) -> GetPayment:
    return request.app.state.get_payment


@router.get("/api/v1/payments/{payment_id}")
async def get_payment(
    payment_id: UUID, use_case: Annotated[GetPayment, Depends(get_payment_reader)]
) -> PaymentDetails:
    payment = await use_case.execute(payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    return PaymentDetails.model_validate(payment, from_attributes=True)
