"""SQLite 저장소. 사용자, 로그인 세션, 구독을 보관한다."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    salt TEXT NOT NULL,
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS subscriptions (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    data TEXT NOT NULL
);
"""


class EmailTakenError(Exception):
    pass


class Store:
    def __init__(self, path: str):
        self.path = path
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # 사용자
    def create_user(self, email: str, salt: str, password_hash: str) -> int:
        try:
            with self._connect() as conn:
                cursor = conn.execute(
                    "INSERT INTO users (email, salt, password_hash) VALUES (?, ?, ?)",
                    (email, salt, password_hash),
                )
                return cursor.lastrowid
        except sqlite3.IntegrityError as err:
            raise EmailTakenError(email) from err

    def find_user_by_email(self, email: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, email, salt, password_hash FROM users WHERE email = ?", (email,)
            ).fetchone()
        return _user_row(row)

    def delete_user(self, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))

    # 로그인 세션
    def create_session(self, token: str, user_id: int) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (token, user_id))

    def find_user_by_token(self, token: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT users.id, users.email, users.salt, users.password_hash
                FROM sessions JOIN users ON users.id = sessions.user_id
                WHERE sessions.token = ?
                """,
                (token,),
            ).fetchone()
        return _user_row(row)

    def delete_session(self, token: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))

    # 구독
    def list_subscriptions(self, user_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT data FROM subscriptions WHERE user_id = ? ORDER BY rowid", (user_id,)
            ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def get_subscription(self, user_id: int, sub_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT data FROM subscriptions WHERE id = ? AND user_id = ?", (sub_id, user_id)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def insert_subscription(self, user_id: int, record: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO subscriptions (id, user_id, data) VALUES (?, ?, ?)",
                (record["id"], user_id, json.dumps(record, ensure_ascii=False)),
            )

    def replace_subscription(self, user_id: int, sub_id: str, record: dict) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE subscriptions SET data = ? WHERE id = ? AND user_id = ?",
                (json.dumps(record, ensure_ascii=False), sub_id, user_id),
            )
            return cursor.rowcount > 0

    def delete_subscription(self, user_id: int, sub_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM subscriptions WHERE id = ? AND user_id = ?", (sub_id, user_id)
            )
            return cursor.rowcount > 0


def _user_row(row) -> dict | None:
    if row is None:
        return None
    return {"id": row[0], "email": row[1], "salt": row[2], "password_hash": row[3]}
