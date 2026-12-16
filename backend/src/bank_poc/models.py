"""ORM models. Portable between PostgreSQL (staging/prod) and SQLite (dev/test)."""

from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Dialect,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Money = Numeric(14, 2)
# SQLite only auto-increments INTEGER PRIMARY KEY columns
BigIntPK = BigInteger().with_variant(Integer(), "sqlite")
JSONDocument = JSON().with_variant(JSONB(), "postgresql")


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware datetime stored in UTC.

    SQLite has no timezone support and returns naive values; they are read back
    as UTC so comparisons with aware datetimes work on both databases.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Naive datetimes are not allowed; use datetime.now(UTC)")
        return value.astimezone(UTC)

    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def str_enum(enum_cls: type[StrEnum], name: str) -> Enum:
    # Stored as VARCHAR + CHECK instead of a native PG enum: simpler migrations
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), onupdate=func.now()
    )


class BankSessionStatus(StrEnum):
    ACTIVE = "active"
    EXPIRED = "expired"
    REVOKED = "revoked"


class TransactionStatus(StrEnum):
    BOOKED = "BOOK"
    PENDING = "PDNG"


class CategoryKind(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"


class RuleField(StrEnum):
    DESCRIPTION = "description"
    COUNTERPARTY = "counterparty"


class RuleMatchType(StrEnum):
    CONTAINS = "contains"
    EXACT = "exact"
    REGEX = "regex"


class CategorySource(StrEnum):
    RULE = "rule"
    AI = "ai"
    MANUAL = "manual"


class SyncStatus(StrEnum):
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


class BankSession(TimestampMixin, Base):
    __tablename__ = "bank_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[str] = mapped_column(String(100), unique=True)
    aspsp_name: Mapped[str] = mapped_column(String(200))
    aspsp_country: Mapped[str] = mapped_column(String(2))
    valid_until: Mapped[datetime] = mapped_column(UTCDateTime())
    status: Mapped[BankSessionStatus] = mapped_column(
        str_enum(BankSessionStatus, "bank_session_status"),
        default=BankSessionStatus.ACTIVE,
        server_default=BankSessionStatus.ACTIVE.value,
    )

    accounts: Mapped[list[Account]] = relationship(back_populates="bank_session")


class Account(TimestampMixin, Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Stable across consents; `uid` changes every time the bank is re-authorized
    identification_hash: Mapped[str] = mapped_column(String(200), unique=True)
    uid: Mapped[str] = mapped_column(String(100), unique=True)
    bank_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("bank_sessions.id", ondelete="SET NULL")
    )
    iban: Mapped[str | None] = mapped_column(String(34))
    name: Mapped[str | None] = mapped_column(String(200))
    product: Mapped[str | None] = mapped_column(String(200))
    cash_account_type: Mapped[str | None] = mapped_column(String(10))
    currency: Mapped[str] = mapped_column(String(3))

    bank_session: Mapped[BankSession | None] = relationship(back_populates="accounts")
    transactions: Mapped[list[Transaction]] = relationship(
        back_populates="account", passive_deletes=True
    )


class Transaction(TimestampMixin, Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("ix_transactions_account_id_booking_date", "account_id", "booking_date"),
    )

    id: Mapped[int] = mapped_column(BigIntPK, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE")
    )
    dedup_hash: Mapped[str] = mapped_column(String(64), unique=True)
    entry_reference: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[TransactionStatus] = mapped_column(
        str_enum(TransactionStatus, "transaction_status")
    )
    booking_date: Mapped[date | None] = mapped_column(Date)
    value_date: Mapped[date | None] = mapped_column(Date)
    transaction_date: Mapped[date | None] = mapped_column(Date)
    # Signed: negative for debits, positive for credits
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3))
    balance_after: Mapped[Decimal | None] = mapped_column(Money)
    description: Mapped[str] = mapped_column(
        Text, default="", server_default=text("''")
    )
    counterparty: Mapped[str | None] = mapped_column(String(200))
    raw: Mapped[dict[str, Any]] = mapped_column(JSONDocument)

    account: Mapped[Account] = relationship(back_populates="transactions")
    category: Mapped[TransactionCategory | None] = relationship(
        back_populates="transaction", passive_deletes=True
    )


class Category(TimestampMixin, Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("parent_id", "name"),
        # NULLs are distinct in unique constraints, so top-level names need their own
        # partial index (portable alternative to PG's NULLS NOT DISTINCT)
        Index(
            "uq_categories_top_level_name",
            "name",
            unique=True,
            postgresql_where=text("parent_id IS NULL"),
            sqlite_where=text("parent_id IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT")
    )
    kind: Mapped[CategoryKind] = mapped_column(str_enum(CategoryKind, "category_kind"))

    parent: Mapped[Category | None] = relationship(
        back_populates="children", remote_side="Category.id"
    )
    children: Mapped[list[Category]] = relationship(back_populates="parent")


class CategoryRule(TimestampMixin, Base):
    __tablename__ = "category_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE")
    )
    field: Mapped[RuleField] = mapped_column(str_enum(RuleField, "rule_field"))
    match_type: Mapped[RuleMatchType] = mapped_column(
        str_enum(RuleMatchType, "rule_match_type")
    )
    pattern: Mapped[str] = mapped_column(String(500))
    # Lower value = evaluated first
    priority: Mapped[int] = mapped_column(default=100, server_default=text("100"))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=true())

    category: Mapped[Category] = relationship()


class TransactionCategory(TimestampMixin, Base):
    __tablename__ = "transaction_categories"
    __table_args__ = (
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
    )

    transaction_id: Mapped[int] = mapped_column(
        BigIntPK, ForeignKey("transactions.id", ondelete="CASCADE"), primary_key=True
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), index=True
    )
    source: Mapped[CategorySource] = mapped_column(
        str_enum(CategorySource, "category_source")
    )
    rule_id: Mapped[int | None] = mapped_column(
        ForeignKey("category_rules.id", ondelete="SET NULL")
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    confirmed: Mapped[bool] = mapped_column(default=False, server_default=false())

    transaction: Mapped[Transaction] = relationship(back_populates="category")
    category: Mapped[Category] = relationship()
    rule: Mapped[CategoryRule | None] = relationship()


class Budget(TimestampMixin, Base):
    __tablename__ = "budgets"
    __table_args__ = (
        UniqueConstraint("category_id", "month"),
        CheckConstraint("EXTRACT(DAY FROM month) = 1", name="month_first_day").ddl_if(
            dialect="postgresql"
        ),
        CheckConstraint("strftime('%d', month) = '01'", name="month_first_day").ddl_if(
            dialect="sqlite"
        ),
        CheckConstraint("limit_amount > 0", name="limit_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE")
    )
    # First day of the month the budget applies to
    month: Mapped[date] = mapped_column(Date)
    limit_amount: Mapped[Decimal] = mapped_column(Money)

    category: Mapped[Category] = relationship()


class Goal(TimestampMixin, Base):
    __tablename__ = "goals"
    __table_args__ = (CheckConstraint("target_amount > 0", name="target_positive"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    target_amount: Mapped[Decimal] = mapped_column(Money)
    target_date: Mapped[date | None] = mapped_column(Date)
    current_amount: Mapped[Decimal] = mapped_column(
        Money, default=Decimal("0"), server_default=text("0")
    )


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE")
    )
    started_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    status: Mapped[SyncStatus] = mapped_column(
        str_enum(SyncStatus, "sync_status"),
        default=SyncStatus.RUNNING,
        server_default=SyncStatus.RUNNING.value,
    )
    fetched_count: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    inserted_count: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)
