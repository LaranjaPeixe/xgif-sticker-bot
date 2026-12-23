from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class Store:
    def __init__(self, data_dir: Path, default_title: str) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "sticker-bot.sqlite3"
        self.default_title = default_title[:64]
        with self.connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS sticker_users (
                    user_id INTEGER PRIMARY KEY,
                    pack_name TEXT,
                    pack_title TEXT NOT NULL,
                    square INTEGER NOT NULL DEFAULT 0,
                    mode TEXT NOT NULL DEFAULT 'balanced',
                    emoji TEXT NOT NULL DEFAULT '✨',
                    updated_at INTEGER NOT NULL DEFAULT (unixepoch())
                )
                """
            )

            db.execute(
                """
                CREATE TABLE IF NOT EXISTS binding (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    owner_id INTEGER,
                    ticket_hash BLOB,
                    expires_at INTEGER
                )
                """
            )
            db.execute("INSERT OR IGNORE INTO binding(singleton) VALUES (1)")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    def owner(self) -> int | None:
        with self.connect() as db:
            return db.execute("SELECT owner_id FROM binding WHERE singleton=1").fetchone()[0]

    def configure_owner(self, uid: int) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE binding SET owner_id=?, ticket_hash=NULL, expires_at=NULL WHERE singleton=1",
                (uid,),
            )

    def issue_ticket(self) -> str:
        ticket = "bind_" + secrets.token_urlsafe(24)
        with self.connect() as db:
            updated = db.execute(
                """UPDATE binding SET ticket_hash=?, expires_at=unixepoch()+172800
                   WHERE singleton=1 AND owner_id IS NULL""",
                (hashlib.sha256(ticket.encode()).digest(),),
            )
            if not updated.rowcount:
                raise ValueError("已有主人，无需绑定。")
        return ticket

    def claim(self, uid: int, ticket: str) -> bool:
        with self.connect() as db:
            updated = db.execute(
                """UPDATE binding SET owner_id=?, ticket_hash=NULL, expires_at=NULL
                   WHERE singleton=1 AND owner_id IS NULL
                     AND ticket_hash=? AND expires_at > unixepoch()""",
                (uid, hashlib.sha256(ticket.encode()).digest()),
            )
            return updated.rowcount == 1

    def get(self, user_id: int) -> dict[str, Any]:
        with self.connect() as db:
            db.execute(
                """
                INSERT OR IGNORE INTO sticker_users(user_id, pack_title)
                VALUES (?, ?)
                """,
                (user_id, self.default_title),
            )
            row = db.execute(
                "SELECT * FROM sticker_users WHERE user_id = ?", (user_id,)
            ).fetchone()
            return dict(row)

    def new_pack(self, user_id: int, title: str) -> None:
        with self.connect() as db:
            db.execute(
                """
                INSERT INTO sticker_users(user_id, pack_title, pack_name)
                VALUES (?, ?, NULL)
                ON CONFLICT(user_id) DO UPDATE SET
                    pack_title = excluded.pack_title,
                    pack_name = NULL,
                    updated_at = unixepoch()
                """,
                (user_id, title[:64]),
            )

    def save_pack(self, user_id: int, pack_name: str, title: str) -> None:
        with self.connect() as db:
            db.execute(
                "UPDATE sticker_users SET pack_name=?, pack_title=?, updated_at=unixepoch() WHERE user_id=?",
                (pack_name, title, user_id),
            )

    def set_option(self, user_id: int, key: str, value: object) -> None:
        if key not in {"square", "mode", "emoji"}:
            raise ValueError("unsupported option")
        self.get(user_id)
        with self.connect() as db:
            db.execute(
                f"UPDATE sticker_users SET {key} = ?, updated_at = unixepoch() WHERE user_id = ?",
                (value, user_id),
            )


def open_store() -> Store:
    data_dir = Path(os.environ.get("DATA_DIR", "./data")).expanduser().resolve()
    return Store(data_dir, os.environ.get("PACK_TITLE", "我的 X 动图").strip() or "我的 X 动图")
