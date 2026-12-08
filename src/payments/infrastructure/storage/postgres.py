from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import DateTime, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from payments.domain.entities import JsonValue, Payment


class Base(DeclarativeBase):
    pass


class PaymentRow(Base):
    __tablename__ = "payments"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Numeric)
    currency: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    payment_metadata: Mapped[dict[str, JsonValue]] = mapped_column("metadata", JSONB)
    status: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    webhook_url: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PostgresPaymentStorage:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def add(self, payment: Payment) -> None:
        async with self._sessions.begin() as session:
            session.add(
                PaymentRow(
                    id=payment.id,
                    amount=payment.amount,
                    currency=payment.currency.value,
                    description=payment.description,
                    payment_metadata=payment.metadata,
                    status=payment.status.value,
                    idempotency_key=payment.idempotency_key,
                    webhook_url=payment.webhook_url,
                    created_at=payment.created_at,
                    processed_at=payment.processed_at,
                )
            )
