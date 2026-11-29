"""Phone Farm batches and their per-device items."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import Any
import uuid

from artemis.config import DB_PATH

try:
    from admin_console.database.connection import db_session
except ImportError:
    from apps.admin_console.database.connection import db_session

ACTIVE_BATCH = ("running", "stopping")
OPEN_ITEM = ("waiting", "dispatched")


class ActiveBatchExists(Exception):
    """Only one batch may be active at a time."""


def _marks(values) -> str:
    return ",".join("?" * len(values))


class FarmRepository:
    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or DB_PATH

    def create(self, batch: dict[str, Any], serials: list[str], now: float) -> str:
        batch_id = str(uuid.uuid4())
        try:
            with db_session(self.db_path) as conn, conn:
                conn.execute(
                    "INSERT INTO farm_batches(id,goal,profile,verification_level,explorer_mode,"
                    "locked_app_package,max_parallel,record_video,status,created_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        batch_id,
                        batch["goal"],
                        batch["profile"],
                        batch.get("verification_level"),
                        batch.get("explorer_mode"),
                        batch.get("locked_app_package"),
                        batch["max_parallel"],
                        int(bool(batch.get("record_video"))),
                        "running",
                        now,
                    ),
                )
                conn.executemany(
                    "INSERT INTO farm_batch_items(id,batch_id,device_serial,position,status)"
                    " VALUES(?,?,?,?,'waiting')",
                    [(str(uuid.uuid4()), batch_id, serial, i) for i, serial in enumerate(serials)],
                )
        except sqlite3.IntegrityError as exc:
            if self.active() is not None:
                raise ActiveBatchExists() from exc
            raise
        return batch_id

    def _with_items(self, conn, row) -> dict[str, Any] | None:
        if row is None:
            return None
        batch = dict(row)
        batch["record_video"] = bool(batch.get("record_video"))
        batch["items"] = [
            dict(item)
            for item in conn.execute(
                "SELECT * FROM farm_batch_items WHERE batch_id=? ORDER BY position", (batch["id"],)
            )
        ]
        return batch

    def get(self, batch_id: str) -> dict[str, Any] | None:
        with db_session(self.db_path) as conn:
            row = conn.execute("SELECT * FROM farm_batches WHERE id=?", (batch_id,)).fetchone()
            return self._with_items(conn, row)

    def active(self) -> dict[str, Any] | None:
        with db_session(self.db_path) as conn:
            row = conn.execute(
                f"SELECT * FROM farm_batches WHERE status IN ({_marks(ACTIVE_BATCH)})",
                ACTIVE_BATCH,
            ).fetchone()
            return self._with_items(conn, row)

    def current(self) -> dict[str, Any] | None:
        """The active batch, else the most recent one."""
        active = self.active()
        if active is not None:
            return active
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM farm_batches ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            return self._with_items(conn, row)

    def item_by_session(self, session_id: str) -> dict[str, Any] | None:
        with db_session(self.db_path) as conn:
            row = conn.execute(
                "SELECT i.*, b.profile AS batch_profile FROM farm_batch_items i"
                " JOIN farm_batches b ON b.id=i.batch_id WHERE i.session_id=?",
                (session_id,),
            ).fetchone()
            return dict(row) if row else None

    def update_item(self, item_id: str, from_status: tuple[str, ...], **fields: Any) -> bool:
        """Change an item only while it is in one of ``from_status``."""
        assignments = ",".join(f"{name}=?" for name in fields)
        with db_session(self.db_path) as conn, conn:
            cursor = conn.execute(
                f"UPDATE farm_batch_items SET {assignments}"
                f" WHERE id=? AND status IN ({_marks(from_status)})",
                (*fields.values(), item_id, *from_status),
            )
            return cursor.rowcount == 1

    def set_batch_status(
        self, batch_id: str, status: str, from_status: tuple[str, ...], finished_at=None
    ) -> bool:
        with db_session(self.db_path) as conn, conn:
            cursor = conn.execute(
                "UPDATE farm_batches SET status=?, finished_at=COALESCE(?,finished_at)"
                f" WHERE id=? AND status IN ({_marks(from_status)})",
                (status, finished_at, batch_id, *from_status),
            )
            return cursor.rowcount == 1

    def interrupt_unfinished(self, now: float) -> int:
        """After a restart the in-memory queue is gone: close what was open."""
        with db_session(self.db_path) as conn, conn:
            conn.execute(
                "UPDATE farm_batch_items SET status='interrupted', verdict='unverified',"
                " error=COALESCE(error,'The server stopped before this device finished'),"
                f" finished_at=? WHERE status IN ({_marks(OPEN_ITEM)})",
                (now, *OPEN_ITEM),
            )
            cursor = conn.execute(
                "UPDATE farm_batches SET status='interrupted', finished_at=?"
                f" WHERE status IN ({_marks(ACTIVE_BATCH)})",
                (now, *ACTIVE_BATCH),
            )
            return cursor.rowcount


farm_repo = FarmRepository()
