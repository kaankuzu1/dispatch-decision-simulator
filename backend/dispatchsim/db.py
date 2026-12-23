"""Storage for operator decisions and experiment runs.

PostgreSQL in the Docker setup, a local SQLite file otherwise.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

from sqlalchemy import JSON, Float, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Decision(Base):
    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created: Mapped[str] = mapped_column(String(32), default=_now)
    truck: Mapped[str] = mapped_column(String(32), index=True)
    wait: Mapped[int] = mapped_column(Integer)
    recommended_wait: Mapped[int] = mapped_column(Integer)
    max_risk: Mapped[float] = mapped_column(Float)
    risk: Mapped[float] = mapped_column(Float)
    expected_completed: Mapped[float] = mapped_column(Float)


class Experiment(Base):
    __tablename__ = "experiments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created: Mapped[str] = mapped_column(String(32), default=_now)
    status: Mapped[str] = mapped_column(String(16), default="running")  # running, done, failed
    source: Mapped[str] = mapped_column(String(16))  # generated or uploaded
    config: Mapped[dict] = mapped_column(JSON)
    summary: Mapped[list | None] = mapped_column(JSON, nullable=True)
    segments: Mapped[list | None] = mapped_column(JSON, nullable=True)
    seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    operations_csv: Mapped[str] = mapped_column(Text)
    results_csv: Mapped[str | None] = mapped_column(Text, nullable=True)


def connect(url: str | None = None) -> sessionmaker:
    url = url or os.environ.get("DATABASE_URL", "sqlite:///dispatchsim.db")
    args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=args, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
