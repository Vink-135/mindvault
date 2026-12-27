import secrets
import time

from sqlalchemy import (JSON, Boolean, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint, create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import settings


def uid() -> str:
    return secrets.token_urlsafe(9)


now = time.time


class Base(DeclarativeBase):
    pass


def _fk(target: str):
    return mapped_column(ForeignKey(target, ondelete="CASCADE"), index=True)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[float] = mapped_column(Float, default=now)


class Login(Base):
    __tablename__ = "logins"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = _fk("users.id")
    expires_at: Mapped[float] = mapped_column(Float)


class Item(Base):
    """One piece of imported content and the state of its processing job."""
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("user_id", "source_key"),)
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=uid)
    user_id: Mapped[str] = _fk("users.id")
    source_key: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # youtube instagram podcast video audio document image article text
    title: Mapped[str] = mapped_column(Text, default="")
    creator: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    duration: Mapped[float | None] = mapped_column(Float)
    words: Mapped[int] = mapped_column(Integer, default=0)
    media: Mapped[str] = mapped_column(Text, default="")
    folder: Mapped[str] = mapped_column(String(80), default="")
    saved: Mapped[bool] = mapped_column(Boolean, default=False)

    # queued processing waiting needs_file failed ready
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(24), default="")
    progress: Mapped[float] = mapped_column(Float, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_at: Mapped[float] = mapped_column(Float, default=0)
    heartbeat: Mapped[float] = mapped_column(Float, default=0)

    brief: Mapped[dict] = mapped_column(JSON, default=dict)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    thoughts: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[float] = mapped_column(Float, default=now, index=True)
    ready_at: Mapped[float | None] = mapped_column(Float)
    opened_at: Mapped[float | None] = mapped_column(Float)


class Segment(Base):
    """One line of the source: transcript line with a time, or a paragraph with a page."""
    __tablename__ = "segments"
    __table_args__ = (UniqueConstraint("item_id", "idx"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[str] = _fk("items.id")
    idx: Mapped[int] = mapped_column(Integer)
    start: Mapped[float | None] = mapped_column(Float)
    end: Mapped[float | None] = mapped_column(Float)
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class Checkpoint(Base):
    """Finished pieces of work, so a restart or a rate limit never repeats them."""
    __tablename__ = "checkpoints"
    __table_args__ = (UniqueConstraint("item_id", "stage", "idx"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[str] = _fk("items.id")
    stage: Mapped[str] = mapped_column(String(24))
    idx: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)


class Insight(Base):
    __tablename__ = "insights"
    __table_args__ = (Index("ix_insight_cat", "user_id", "category"),)
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=uid)
    user_id: Mapped[str] = _fk("users.id")
    item_id: Mapped[str] = _fk("items.id")
    line: Mapped[int] = mapped_column(Integer, default=0)
    start: Mapped[float | None] = mapped_column(Float)
    page: Mapped[int | None] = mapped_column(Integer)
    also_at: Mapped[list] = mapped_column(JSON, default=list)
    title: Mapped[str] = mapped_column(Text)
    idea: Mapped[str] = mapped_column(Text)
    simple: Mapped[str] = mapped_column(Text, default="")
    why: Mapped[str] = mapped_column(Text, default="")
    example: Mapped[str] = mapped_column(Text, default="")
    apply: Mapped[str] = mapped_column(Text, default="")
    quote: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(80))
    subcategory: Mapped[str] = mapped_column(String(80), default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    tier: Mapped[str] = mapped_column(String(12))  # critical high interesting supporting low
    importance: Mapped[int] = mapped_column(Integer)
    usefulness: Mapped[int] = mapped_column(Integer)
    novelty: Mapped[int] = mapped_column(Integer)
    score: Mapped[int] = mapped_column(Integer, index=True)
    read_seconds: Mapped[int] = mapped_column(Integer, default=30)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    saved: Mapped[bool] = mapped_column(Boolean, default=False)
    highlighted: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    read_at: Mapped[float | None] = mapped_column(Float)
    applied_at: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[float] = mapped_column(Float, default=now)


class Action(Base):
    __tablename__ = "actions"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=uid)
    user_id: Mapped[str] = _fk("users.id")
    item_id: Mapped[str] = _fk("items.id")
    insight_id: Mapped[str | None] = mapped_column(String(24))
    kind: Mapped[str] = mapped_column(String(12))  # action start stop experiment
    text: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text, default="")
    area: Mapped[str] = mapped_column(String(40), default="")
    pos: Mapped[int] = mapped_column(Integer, default=0)
    done_at: Mapped[float | None] = mapped_column(Float)


class Card(Base):
    __tablename__ = "cards"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=uid)
    user_id: Mapped[str] = _fk("users.id")
    item_id: Mapped[str] = _fk("items.id")
    insight_id: Mapped[str] = _fk("insights.id")
    front: Mapped[str] = mapped_column(Text)
    back: Mapped[str] = mapped_column(Text)
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval: Mapped[float] = mapped_column(Float, default=0)  # days
    reps: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[float] = mapped_column(Float, default=now, index=True)
    last_at: Mapped[float | None] = mapped_column(Float)


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = _fk("users.id")
    card_id: Mapped[str] = _fk("cards.id")
    rating: Mapped[int] = mapped_column(Integer)  # 1 again .. 4 easy
    interval_before: Mapped[float] = mapped_column(Float)
    at: Mapped[float] = mapped_column(Float, default=now)


class Question(Base):
    __tablename__ = "questions"
    id: Mapped[str] = mapped_column(String(24), primary_key=True, default=uid)
    user_id: Mapped[str] = _fk("users.id")
    item_id: Mapped[str] = _fk("items.id")
    insight_id: Mapped[str] = _fk("insights.id")
    kind: Mapped[str] = mapped_column(String(12))  # choice scenario
    question: Mapped[str] = mapped_column(Text)
    options: Mapped[list] = mapped_column(JSON)
    answer: Mapped[int] = mapped_column(Integer)
    explanation: Mapped[str] = mapped_column(Text, default="")
    asked: Mapped[int] = mapped_column(Integer, default=0)
    correct: Mapped[int] = mapped_column(Integer, default=0)
    last_at: Mapped[float | None] = mapped_column(Float)


class Event(Base):
    """XP ledger. `key` is unique per user, so the same learning never pays twice."""
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = _fk("users.id")
    key: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(16))
    xp: Mapped[int] = mapped_column(Integer, default=0)
    day: Mapped[str] = mapped_column(String(10), index=True)
    at: Mapped[float] = mapped_column(Float, default=now)


class Minutes(Base):
    __tablename__ = "minutes"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    seconds: Mapped[int] = mapped_column(Integer, default=0)
    last_ping: Mapped[float] = mapped_column(Float, default=0)


_sqlite = settings.db_url.startswith("sqlite")
engine = create_engine(settings.db_url, pool_pre_ping=True,
                       connect_args={"timeout": 30, "check_same_thread": False} if _sqlite else {})
if _sqlite:
    @event.listens_for(engine, "connect")
    def _pragmas(conn, _):
        for p in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON", "busy_timeout=30000"):
            conn.execute(f"PRAGMA {p}")

Session = sessionmaker(engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
