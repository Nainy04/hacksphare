"""Persistent data model. Money, stock and credit only ever change through services/ code, never the LLM."""
from __future__ import annotations

from datetime import datetime, date

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text,
                        UniqueConstraint, Index)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now()


class Product(Base):
    __tablename__ = "products"
    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    name_ur: Mapped[str | None] = mapped_column(String(200), nullable=True)
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    unit: Mapped[str] = mapped_column(String(20))            # canonical: kg | pack | dozen | litre | piece
    price: Mapped[float] = mapped_column(Float)              # base list price per unit
    bulk_min_qty: Mapped[float | None] = mapped_column(Float, nullable=True)
    bulk_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    piece_price: Mapped[float | None] = mapped_column(Float, nullable=True)   # e.g. Rs 30/egg
    pieces_per_unit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stock: Mapped[float] = mapped_column(Float, default=0)
    low_stock_threshold: Mapped[float] = mapped_column(Float, default=5)
    category: Mapped[str] = mapped_column(String(40), default="general")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class DailyPrice(Base):
    __tablename__ = "daily_prices"
    __table_args__ = (UniqueConstraint("sku", "day"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"))
    day: Mapped[date] = mapped_column(Date, index=True)
    price: Mapped[float] = mapped_column(Float)
    bulk_price: Mapped[float | None] = mapped_column(Float, nullable=True)


class Customer(Base):
    __tablename__ = "customers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ctype: Mapped[str] = mapped_column(String(20), default="new")   # household | wholesale | new
    credit_limit: Mapped[float] = mapped_column(Float, default=0)
    balance: Mapped[float] = mapped_column(Float, default=0)        # amount owed to the shop
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    orders: Mapped[list["Order"]] = relationship(back_populates="customer")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_status_created", "status", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    status: Mapped[str] = mapped_column(String(40), default="pending_clarification")
    version: Mapped[int] = mapped_column(Integer, default=0)
    payment_mode: Mapped[str] = mapped_column(String(20), default="cash")
    delivery_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    subtotal: Mapped[float] = mapped_column(Float, default=0)
    discount: Mapped[float] = mapped_column(Float, default=0)
    total: Mapped[float] = mapped_column(Float, default=0)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)          # order-level pending issues, flags
    risk_flags: Mapped[list] = mapped_column(JSON, default=list)
    is_historical: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)
    customer: Mapped[Customer] = relationship(back_populates="orders")
    lines: Mapped[list["OrderLine"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                    order_by="OrderLine.id")
    revisions: Mapped[list["OrderRevision"]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                            order_by="OrderRevision.version")


class OrderLine(Base):
    __tablename__ = "order_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    sku: Mapped[str | None] = mapped_column(ForeignKey("products.sku"), nullable=True)
    raw_text: Mapped[str] = mapped_column(String(300), default="")
    item_phrase: Mapped[str] = mapped_column(String(120), default="")   # what the customer called it
    qty: Mapped[float] = mapped_column(Float, default=0)
    unit: Mapped[str] = mapped_column(String(20), default="")
    unit_price: Mapped[float] = mapped_column(Float, default=0)
    list_total: Mapped[float] = mapped_column(Float, default=0)
    line_total: Mapped[float] = mapped_column(Float, default=0)
    bulk_applied: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    match_reason: Mapped[str] = mapped_column(String(200), default="")
    substituted_from: Mapped[str | None] = mapped_column(String(40), nullable=True)
    pending: Mapped[list] = mapped_column(JSON, default=list)   # unresolved issue codes, asked one at a time
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    order: Mapped[Order] = relationship(back_populates="lines")


class OrderRevision(Base):
    __tablename__ = "order_revisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON)
    diff: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    order: Mapped[Order] = relationship(back_populates="revisions")


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    draft_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    active_order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_question: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    language: Mapped[str] = mapped_column(String(20), default="roman_urdu")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_phone_created", "phone", "created_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phone: Mapped[str] = mapped_column(String(40))
    direction: Mapped[str] = mapped_column(String(4))          # in | out
    kind: Mapped[str] = mapped_column(String(10), default="text")   # text | audio | image | system
    text: Mapped[str] = mapped_column(Text, default="")
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    media_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    media_mime: Mapped[str | None] = mapped_column(String(80), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    client_msg_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    options: Mapped[list] = mapped_column(JSON, default=list)    # quick-reply buttons for the customer
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trace_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attachment: Mapped[dict | None] = mapped_column(JSON, nullable=True)   # e.g. invoice link
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Decision(Base):
    __tablename__ = "decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dtype: Mapped[str] = mapped_column(String(40))   # credit_approval | packed_edit | complaint | out_of_scope | duplicate | price_dispute
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    phone: Mapped[str] = mapped_column(String(40))
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(String(10), default="medium")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    resolution: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kind: Mapped[str] = mapped_column(String(30))   # opening_balance | credit_sale | adjustment | payment | cash_sale
    amount: Mapped[float] = mapped_column(Float)    # +ve increases what customer owes
    balance_after: Mapped[float] = mapped_column(Float)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), index=True)
    delta: Mapped[float] = mapped_column(Float)
    stock_after: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(200))
    order_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class LearnedAlias(Base):
    """Owner corrections. A phrase -> sku mapping, optionally scoped to one customer."""
    __tablename__ = "learned_aliases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    phrase: Mapped[str] = mapped_column(String(120), index=True)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"))
    customer_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Trace(Base):
    __tablename__ = "traces"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phone: Mapped[str] = mapped_column(String(40), default="")
    input_kind: Mapped[str] = mapped_column(String(10), default="text")
    steps: Mapped[list] = mapped_column(JSON, default=list)
    extraction: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    risk_flags: Mapped[list] = mapped_column(JSON, default=list)
    ai_mode: Mapped[str] = mapped_column(String(20), default="none")   # gemini | fallback_rules | none
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thought_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class WaDelivery(Base):
    """Delivery state of an outbound message on WhatsApp (queued -> sent -> delivered -> read, or failed)."""
    __tablename__ = "wa_deliveries"
    message_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    wa_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    error: Mapped[str | None] = mapped_column(String(400), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class MediaFile(Base):
    """Processed customer media (compressed JPEG / audio). Kept in the database so every server instance
    (including Vercel Functions, whose disks are per-instance) can serve it."""
    __tablename__ = "media_files"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    mime: Mapped[str] = mapped_column(String(60))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    size: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class MediaAnalysis(Base):
    """Result of reading a voice note or photo, shown to the customer for review before it becomes an order."""
    __tablename__ = "media_analyses"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    phone: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    media_name: Mapped[str] = mapped_column(String(80))
    extraction: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    preview: Mapped[dict] = mapped_column(JSON, default=dict)
    trace_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
