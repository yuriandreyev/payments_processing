from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from payments.domain.entities import JsonValue, OutboxEvent, Payment
from payments.domain.enums import Currency, PaymentStatus
from payments.domain.exceptions import IdempotencyConflict


class Base(DeclarativeBase):
    pass


class PaymentRow(Base):
    __tablename__ = "payments"

    __table_args__ = (
        CheckConstraint(
            "amount > 0 AND amount <= 9999999999999999.99",
            name="payments_amount_positive",
        ),
        CheckConstraint(
            "currency IN ('RUB', 'USD', 'EUR')", name="payments_currency_allowed"
        ),
        CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed')",
            name="payments_status_allowed",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3))
    description: Mapped[str] = mapped_column(Text)
    metadata_: Mapped[dict[str, JsonValue]] = mapped_column(
        "metadata", JSONB, server_default="{}"
    )
    status: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(255), unique=True)
    webhook_url: Mapped[str] = mapped_column(Text)
    webhook_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    def to_domain(self) -> Payment:
        return Payment(
            id=self.id,
            amount=self.amount,
            currency=Currency(self.currency),
            description=self.description,
            metadata=self.metadata_,
            status=PaymentStatus(self.status),
            idempotency_key=self.idempotency_key,
            webhook_url=self.webhook_url,
            webhook_sent_at=self.webhook_sent_at,
            created_at=self.created_at,
            processed_at=self.processed_at,
        )


class OutboxRow(Base):
    __tablename__ = "outbox"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    payment_id: Mapped[UUID] = mapped_column(ForeignKey("payments.id"))
    event_type: Mapped[str] = mapped_column(String)
    payload: Mapped[dict[str, JsonValue]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("payment_id", "event_type", name="uq_outbox_payment_event"),
        Index(
            "ix_outbox_unpublished",
            created_at,
            id,
            postgresql_where=published_at.is_(None),
        ),
    )


class PostgresPaymentStorage:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create_with_event(self, payment: Payment, event: OutboxEvent) -> Payment:
        statement = (
            insert(PaymentRow)
            .values(
                id=payment.id,
                amount=payment.amount,
                currency=payment.currency.value,
                description=payment.description,
                metadata_=payment.metadata,
                status=payment.status.value,
                idempotency_key=payment.idempotency_key,
                webhook_url=payment.webhook_url,
                webhook_sent_at=payment.webhook_sent_at,
                created_at=payment.created_at,
                processed_at=payment.processed_at,
            )
            .on_conflict_do_nothing(index_elements=[PaymentRow.idempotency_key])
            .returning(PaymentRow.id)
        )
        async with self._sessions.begin() as session:
            if await session.scalar(statement) is not None:
                session.add(
                    OutboxRow(
                        id=event.id,
                        payment_id=event.payment_id,
                        event_type=event.event_type,
                        payload=event.payload,
                        created_at=event.created_at,
                        published_at=event.published_at,
                    )
                )
                return payment

            # A separate statement sees the winning transaction at READ COMMITTED.
            row = await session.scalar(
                select(PaymentRow).where(
                    PaymentRow.idempotency_key == payment.idempotency_key,
                    PaymentRow.amount == payment.amount,
                    PaymentRow.currency == payment.currency.value,
                    PaymentRow.description == payment.description,
                    PaymentRow.metadata_ == payment.metadata,
                    PaymentRow.webhook_url == payment.webhook_url,
                )
            )
            if row is None:
                raise IdempotencyConflict(
                    "Idempotency key already used for a different payment"
                )
            return row.to_domain()

    async def get_by_id(self, payment_id: UUID) -> Payment | None:
        async with self._sessions() as session:
            row = await session.get(PaymentRow, payment_id)
            return row.to_domain() if row is not None else None
