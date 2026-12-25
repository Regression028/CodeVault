from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import settings


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class SessionRecord(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    title: Mapped[str] = mapped_column(String(200), default="New task")
    model: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(40), default="idle")
    source_repo_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    workspace_path: Mapped[str] = mapped_column(Text)
    sandbox_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    steps_taken: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utc_now, onupdate=_utc_now
    )

    events: Mapped[list["EventRecord"]] = relationship(
        back_populates="session",
        cascade="all, delete-orphan",
        order_by="EventRecord.id",
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "model": self.model,
            "status": self.status,
            "source_repo_path": self.source_repo_path,
            "workspace_path": self.workspace_path,
            "sandbox_id": self.sandbox_id,
            "steps_taken": self.steps_taken,
            "total_tokens": self.total_tokens,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class EventRecord(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("sessions.id", ondelete="CASCADE"), index=True
    )
    event_type: Mapped[str] = mapped_column(String(40))
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now)

    session: Mapped[SessionRecord] = relationship(back_populates="events")

    def to_dict(self) -> dict[str, Any]:
        try:
            payload = json.loads(self.payload_json)
        except json.JSONDecodeError:
            payload = {"raw": self.payload_json}
        return {
            "id": self.id,
            "session_id": self.session_id,
            "type": self.event_type,
            "payload": payload,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


settings.resolved_database_path.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(
    f"sqlite:///{settings.resolved_database_path}",
    connect_args={"check_same_thread": False},
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    # WAL allows concurrent UI reads while the background agent writes events
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    # Mark any sessions left "running" from a previous crash as interrupted
    with SessionLocal() as db:
        stale = db.query(SessionRecord).filter(SessionRecord.status == "running").all()
        for s in stale:
            s.status = "interrupted"
        if stale:
            db.commit()


def append_event(session_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as db:
        record = EventRecord(
            session_id=session_id,
            event_type=event_type,
            payload_json=json.dumps(payload),
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record.to_dict()
