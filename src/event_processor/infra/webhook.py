import httpx

from payments.domain.entities import Payment
from payments.domain.exceptions import InvalidPaymentState


async def send_webhook(client: httpx.AsyncClient, payment: Payment) -> None:
    if payment.processed_at is None:
        raise InvalidPaymentState("Webhook delivery requires a processing timestamp")
    response = await client.post(
        payment.webhook_url,
        json={
            "payment_id": str(payment.id),
            "status": payment.status.value,
            "amount": format(payment.amount, ".2f"),
            "currency": payment.currency.value,
            "processed_at": payment.processed_at.isoformat(),
        },
    )
    response.raise_for_status()
