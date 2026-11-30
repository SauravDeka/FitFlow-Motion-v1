"""Persistence for the chat coach, isolated from the practice session database."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app


def _connect():
    database_path = current_app.config["COACH_CHAT_DATABASE"]
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def _connection():
    connection = _connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def init_chat_database(app):
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.setdefault("COACH_CHAT_DATABASE", str(Path(app.instance_path) / "coach_chat.sqlite"))
    db = sqlite3.connect(app.config["COACH_CHAT_DATABASE"], timeout=10)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS coach_conversations (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                owner      TEXT NOT NULL,
                title      TEXT NOT NULL DEFAULT 'New conversation',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_coach_conversations_owner_updated
                ON coach_conversations(owner, updated_at DESC);
            CREATE TABLE IF NOT EXISTS coach_messages (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id INTEGER NOT NULL REFERENCES coach_conversations(id) ON DELETE CASCADE,
                role            TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content         TEXT NOT NULL,
                created_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_coach_messages_conversation
                ON coach_messages(conversation_id, id);
            """
        )
    finally:
        db.close()


def list_conversations(owner):
    with _connection() as db:
        rows = db.execute(
            """SELECT c.id, c.title, datetime(c.updated_at, 'localtime') AS updated_at,
                      (SELECT content FROM coach_messages m
                       WHERE m.conversation_id = c.id ORDER BY m.id DESC LIMIT 1) AS last_message
               FROM coach_conversations c WHERE c.owner = ?
               ORDER BY c.updated_at DESC, c.id DESC""",
            (owner,),
        ).fetchall()
    return [dict(row) for row in rows]


def create_conversation(owner):
    with _connection() as db:
        cursor = db.execute("INSERT INTO coach_conversations(owner) VALUES (?)", (owner,))
        return cursor.lastrowid


def conversation_exists(owner, conversation_id):
    with _connection() as db:
        return db.execute(
            "SELECT 1 FROM coach_conversations WHERE id = ? AND owner = ?",
            (int(conversation_id), owner),
        ).fetchone() is not None


def delete_conversation(owner, conversation_id):
    with _connection() as db:
        cursor = db.execute(
            "DELETE FROM coach_conversations WHERE id = ? AND owner = ?",
            (int(conversation_id), owner),
        )
        return cursor.rowcount > 0


def get_messages(owner, conversation_id):
    with _connection() as db:
        rows = db.execute(
            """SELECT m.role, m.content, datetime(m.created_at, 'localtime') AS created_at
               FROM coach_messages m JOIN coach_conversations c ON c.id = m.conversation_id
               WHERE c.id = ? AND c.owner = ? ORDER BY m.id""",
            (int(conversation_id), owner),
        ).fetchall()
    return [dict(row) for row in rows]


def get_recent_context(owner, conversation_id, limit=20):
    with _connection() as db:
        rows = db.execute(
            """SELECT m.role, m.content FROM coach_messages m
               JOIN coach_conversations c ON c.id = m.conversation_id
               WHERE c.id = ? AND c.owner = ? ORDER BY m.id DESC LIMIT ?""",
            (int(conversation_id), owner, int(limit)),
        ).fetchall()
    return [{"role": row["role"], "content": row["content"]} for row in reversed(rows)]


def save_exchange(owner, conversation_id, user_message, assistant_message):
    title = " ".join(user_message.split())[:56]
    with _connection() as db:
        conversation = db.execute(
            "SELECT title FROM coach_conversations WHERE id = ? AND owner = ?",
            (int(conversation_id), owner),
        ).fetchone()
        if conversation is None:
            return False
        db.executemany(
            "INSERT INTO coach_messages(conversation_id, role, content) VALUES (?, ?, ?)",
            [
                (int(conversation_id), "user", user_message),
                (int(conversation_id), "assistant", assistant_message),
            ],
        )
        db.execute(
            """UPDATE coach_conversations SET
                   title = CASE WHEN title = 'New conversation' THEN ? ELSE title END,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = ? AND owner = ?""",
            (title or "New conversation", int(conversation_id), owner),
        )
        return True
