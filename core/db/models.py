from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from core.db.types import DecimalString
from core.timeutil import utcnow_naive


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    language: Mapped[str] = mapped_column(String(8), default="ru")
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Moscow")
    digest_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    digest_hour: Mapped[int] = mapped_column(Integer, default=10)
    digest_minute: Mapped[int] = mapped_column(Integer, default=0)
    default_fee_pct: Mapped[Decimal] = mapped_column(DecimalString, default=Decimal("0"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)

    tracked_assets: Mapped[list[TrackedAsset]] = relationship(back_populates="user")


class Asset(Base):
    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("kind", "external_id", name="uq_assets_kind_external"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    external_id: Mapped[str] = mapped_column(String(255))
    symbol: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(255))
    currency: Mapped[str] = mapped_column(String(12))
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class TrackedAsset(Base):
    __tablename__ = "tracked_assets"
    __table_args__ = (
        Index("ix_tracked_user_deleted", "user_id", "is_deleted"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id"), index=True)

    alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    alert_direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    target_price: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    target_change_pct: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    alert_reference_price: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    alert_armed: Mapped[bool] = mapped_column(Boolean, default=True)
    last_alert_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)

    user: Mapped[User] = relationship(back_populates="tracked_assets")
    asset: Mapped[Asset] = relationship(lazy="joined")
    positions: Mapped[list[Position]] = relationship(back_populates="tracked_asset")


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (
        Index("ix_positions_user_status", "user_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), index=True)
    tracked_asset_id: Mapped[int] = mapped_column(
        ForeignKey("tracked_assets.id"), index=True
    )

    buy_price: Mapped[Decimal] = mapped_column(DecimalString)
    quantity: Mapped[Decimal] = mapped_column(DecimalString)
    buy_fee_pct: Mapped[Decimal] = mapped_column(DecimalString, default=Decimal("0"))
    buy_fee_total: Mapped[Decimal] = mapped_column(DecimalString, default=Decimal("0"))
    sell_fee_pct: Mapped[Decimal] = mapped_column(DecimalString, default=Decimal("0"))
    buy_fx_rate: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)

    status: Mapped[str] = mapped_column(String(8), default="open")
    sell_price: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    sell_fee_abs: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    realized_pnl: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    realized_pnl_base: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    tracked_asset: Mapped[TrackedAsset] = relationship(back_populates="positions")


class LastQuote(Base):
    __tablename__ = "last_quotes"

    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True
    )
    price: Mapped[Decimal] = mapped_column(DecimalString)
    currency: Mapped[str] = mapped_column(String(12))
    change_24h_abs: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    change_24h_pct: Mapped[Decimal | None] = mapped_column(DecimalString, nullable=True)
    market_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source: Mapped[str] = mapped_column(String(64), default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)


class PriceHistory(Base):
    __tablename__ = "price_history"
    __table_args__ = (
        Index("ix_history_asset_ts", "asset_id", "ts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), index=True
    )
    price: Mapped[Decimal] = mapped_column(DecimalString)
    currency: Mapped[str] = mapped_column(String(12))
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)
