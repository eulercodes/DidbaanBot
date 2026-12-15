"""The database schema.

Tenancy: a *workspace* is the unit of privacy (what used to be one Google Sheet). Every row of budget data carries a
`workspace_id`, and the store (store.py) only ever queries with it. People reach a workspace through a *membership*
(owner / editor / viewer). A person is a *user*; the same user can be signed in from several chat apps through
several *identities* (platform + external id).
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING = {"ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s",
          "ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
          "pk": "pk_%(table_name)s"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


KINDS = ("personal", "couple", "family", "business")
ROLES = ("viewer", "editor", "owner")           # ascending power
TTYPES = ("Income", "Expense", "Debt", "Savings")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    locale: Mapped[str] = mapped_column(String(8), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The workspace the person is working in right now (they may belong to several).
    active_workspace_id: Mapped[int | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL", use_alter=True, name="fk_users_active_workspace"), nullable=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)       # width, calendar, reminder switches
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)


class Identity(Base):
    """One account on one chat platform. (platform, external_id) is unique, so one Telegram account is one person."""
    __tablename__ = "identities"
    __table_args__ = (UniqueConstraint("platform", "external_id", name="uq_identity_platform_external"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    platform: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str] = mapped_column(String(64))
    chat_id: Mapped[str] = mapped_column(String(64))               # where to send messages (equals external_id in private chats)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    meta: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)   # adapter state: the panel message, the live menu
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(16), default="personal")
    currency: Mapped[str] = mapped_column(String(16), default="Toman")
    timezone: Mapped[str] = mapped_column(String(48), default="Asia/Tehran")
    opening: Mapped[float | None] = mapped_column(Float, nullable=True)       # money held before the first entry (/balance)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)          # job markers, AI counters, last bulk update


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id", name="uq_membership_workspace_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(8), default="editor")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invite(Base):
    """A code that adds somebody to a workspace. Only the hash of the code is stored."""
    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(8), default="editor")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class LinkCode(Base):
    """A short-lived code that attaches a second chat account (for example Bale) to an existing person."""
    __tablename__ = "link_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("workspace_id", "cat", "sub", name="uq_category_workspace_cat_sub"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    cat: Mapped[str] = mapped_column(String(80))
    sub: Mapped[str] = mapped_column(String(80))
    color: Mapped[str] = mapped_column(String(6), default="6B7280")
    ttype: Mapped[str] = mapped_column(String(8), default="Expense")
    position: Mapped[int] = mapped_column(Integer, default=0)


class Budget(Base):
    """Monthly budget of one category. Expense budgets are negative and Income positive (the old sheet's convention).
    `auto` = "debt_min" makes the amount follow the minimum payments of the debts that are not paid off yet."""
    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("workspace_id", "category", name="uq_budget_workspace_category"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    category: Mapped[str] = mapped_column(String(80))
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    note: Mapped[str] = mapped_column(String(200), default="")
    auto: Mapped[str | None] = mapped_column(String(16), nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Debt(Base):
    __tablename__ = "debts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    original: Mapped[float] = mapped_column(Float, default=0.0)
    current: Mapped[float] = mapped_column(Float, default=0.0)
    minpay: Mapped[float] = mapped_column(Float, default=0.0)
    rate: Mapped[float] = mapped_column(Float, default=0.0)                    # a fraction: 0.03 = 3 %
    due_day: Mapped[int | None] = mapped_column(Integer, nullable=True)        # day of the (Jalali) month
    position: Mapped[int] = mapped_column(Integer, default=0)


class Goal(Base):
    __tablename__ = "goals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    target: Mapped[float] = mapped_column(Float, default=0.0)
    current: Mapped[float] = mapped_column(Float, default=0.0)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Bill(Base):
    __tablename__ = "bills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    due_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount: Mapped[float] = mapped_column(Float, default=0.0)
    paid: Mapped[bool] = mapped_column(Boolean, default=False)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Transaction(Base):
    """One entry. `amount` is signed: income positive, everything else negative. Category and sub-category are kept
    as text (like the sheet did), so renaming a category in the list never rewrites history."""
    __tablename__ = "transactions"
    __table_args__ = (Index("ix_transactions_ws_date", "workspace_id", "date"),
                      Index("ix_transactions_ws_deleted", "workspace_id", "deleted_at"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    date: Mapped[date] = mapped_column(Date)                                   # Gregorian; shown as Jalali
    cat: Mapped[str] = mapped_column(String(80))
    sub: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(500), default="")
    amount: Mapped[float] = mapped_column(Float)
    ttype: Mapped[str] = mapped_column(String(8), default="Expense")
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[str] = mapped_column(String(8), default="bot")              # bot | sms | import | bulk | recur
    side: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)   # the debt or goal balance this entry moved


class Recurring(Base):
    """An entry that happens every month (rent, salary, a subscription). `day` is the Jalali day of the month (a shorter
    month uses its last day). `mode` "auto" posts it by itself, "ask" asks the budget's editors to confirm. `last_month`
    ('1405-09') is the month it was last posted or skipped, which is what keeps it from being posted twice."""
    __tablename__ = "recurring"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    ttype: Mapped[str] = mapped_column(String(8), default="Expense")           # Expense | Income
    cat: Mapped[str] = mapped_column(String(80))
    sub: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(500), default="")
    amount: Mapped[float] = mapped_column(Float)                              # positive; the type gives the sign
    day: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(8), default="ask")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_month: Mapped[str | None] = mapped_column(String(7), nullable=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Session(Base):
    """Where a person is in a conversation (an open form, a search, a bulk update). One row per user, so any process
    can serve the next message."""
    __tablename__ = "sessions"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    data: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class KV(Base):
    """Small global facts: the daily AI counter over all workspaces, rate-limit marks."""
    __tablename__ = "kv"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    """Who changed membership or settings of a workspace, and when (no budget amounts are recorded here)."""
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
