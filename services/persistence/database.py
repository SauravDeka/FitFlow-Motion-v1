"""SQLite persistence for FitFlow Motion."""

import sqlite3
import json
from pathlib import Path

from flask import current_app, g


def init_app(app):
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.setdefault("DATABASE", str(Path(app.instance_path) / "fitness_coach.db"))
    app.teardown_appcontext(close_db)
    with app.app_context():
        init_db()


def get_db():
    if "db" not in g:
        connection = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        g.db = connection
    return g.db


def close_db(_error=None):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db():
    db = get_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            username   TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS exercises (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id       INTEGER NOT NULL REFERENCES users(id),
            exercise_name TEXT    NOT NULL,
            reps          INTEGER NOT NULL DEFAULT 0,
            sets          INTEGER NOT NULL DEFAULT 0,
            time          REAL    NOT NULL DEFAULT 0,
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS meditation_sessions (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id          INTEGER NOT NULL REFERENCES users(id),
            duration_minutes INTEGER NOT NULL,
            music            TEXT NOT NULL DEFAULT 'No music',
            completed        INTEGER NOT NULL DEFAULT 0,
            report_json      TEXT NOT NULL DEFAULT '{}',
            created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS yoga_sessions (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id          INTEGER NOT NULL REFERENCES users(id),
            sequence_name    TEXT NOT NULL DEFAULT 'Surya Namaskar',
            rounds           INTEGER NOT NULL DEFAULT 0,
            duration_seconds REAL NOT NULL DEFAULT 0,
            created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS yoga_reports (
            id                    INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id               INTEGER NOT NULL REFERENCES users(id),
            sequence_name         TEXT NOT NULL DEFAULT 'Surya Namaskar',
            duration_seconds      REAL NOT NULL DEFAULT 0,
            completed_postures    INTEGER NOT NULL DEFAULT 0,
            estimate_percent      REAL,
            tracking_coverage     REAL NOT NULL DEFAULT 0,
            report_json           TEXT NOT NULL,
            created_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    meditation_columns = {row["name"] for row in db.execute("PRAGMA table_info(meditation_sessions)").fetchall()}
    if "report_json" not in meditation_columns:
        db.execute("ALTER TABLE meditation_sessions ADD COLUMN report_json TEXT NOT NULL DEFAULT '{}' ")
    db.commit()
    _consolidate_daily_exercise_rows(db)


def _consolidate_daily_exercise_rows(db):
    """Merge legacy per-set rows into one row per user/exercise/date."""
    duplicate_days = db.execute(
        """SELECT user_id,
                  exercise_name,
                  date(created_at) AS workout_date,
                  MIN(id) AS keep_id,
                  SUM(reps) AS reps,
                  SUM(sets) AS sets,
                  SUM(time) AS time
           FROM exercises
           WHERE date(created_at) IS NOT NULL
           GROUP BY user_id, exercise_name, date(created_at)
           HAVING COUNT(*) > 1"""
    ).fetchall()

    try:
        for day in duplicate_days:
            db.execute(
                """UPDATE exercises
                   SET reps = ?, sets = ?, time = ?
                   WHERE id = ?""",
                (day["reps"], day["sets"], day["time"], day["keep_id"]),
            )
            db.execute(
                """DELETE FROM exercises
                   WHERE user_id = ?
                     AND exercise_name = ?
                     AND date(created_at) = ?
                     AND id <> ?""",
                (day["user_id"], day["exercise_name"], day["workout_date"], day["keep_id"]),
            )
        db.commit()
    except Exception:
        db.rollback()
        raise


def get_or_create_user(username):
    db = get_db()
    db.execute("INSERT OR IGNORE INTO users (username) VALUES (?)", (username,))
    db.commit()
    return db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()


def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def add_exercise(user_id, exercise_name, reps, sets, elapsed_seconds):
    """Accumulate exercise totals into one row per user, exercise, and day."""
    db = get_db()
    values = (int(user_id), exercise_name)
    reps = int(reps)
    sets = int(sets)
    try:
        existing = db.execute(
            """SELECT MIN(id) AS keep_id,
                      COUNT(*) AS row_count,
                      COALESCE(SUM(reps), 0) AS reps,
                      COALESCE(SUM(sets), 0) AS sets,
                      COALESCE(SUM(time), 0) AS time
               FROM exercises
               WHERE user_id = ?
                 AND exercise_name = ?
                 AND date(created_at) = date('now')""",
            values,
        ).fetchone()

        if existing["keep_id"] is None:
            db.execute(
                """INSERT INTO exercises
                   (user_id, exercise_name, reps, sets, time)
                   VALUES (?, ?, ?, ?, ?)""",
                (int(user_id), exercise_name, reps, sets, float(elapsed_seconds)),
            )
        else:
            keep_id = existing["keep_id"]
            db.execute(
                """UPDATE exercises
                   SET reps = ?, sets = ?, time = ?
                   WHERE id = ?""",
                (
                    int(existing["reps"]) + reps,
                    int(existing["sets"]) + sets,
                    float(existing["time"]) + float(elapsed_seconds),
                    keep_id,
                ),
            )
            if existing["row_count"] > 1:
                db.execute(
                    """DELETE FROM exercises
                       WHERE user_id = ?
                         AND exercise_name = ?
                         AND date(created_at) = date('now')
                         AND id <> ?""",
                    (*values, keep_id),
                )
        db.commit()
    except Exception:
        db.rollback()
        raise


def get_users_exercises(user_id):
    """Return one combined exercise total per calendar day, newest first."""
    return get_db().execute(
        """SELECT exercise_name,
                  date(created_at) AS workout_date,
                  SUM(reps) AS reps,
                  SUM(sets) AS sets,
                  SUM(time) AS time
           FROM exercises
           WHERE user_id = ?
           GROUP BY exercise_name, date(created_at)
           ORDER BY date(created_at) DESC, exercise_name ASC""",
        (int(user_id),),
    ).fetchall()


def add_meditation_session(user_id, duration_minutes, music, completed=False, report=None):
    db = get_db()
    cursor = db.execute(
        """INSERT INTO meditation_sessions
           (user_id, duration_minutes, music, completed, report_json)
           VALUES (?, ?, ?, ?, ?)""",
        (int(user_id), int(duration_minutes), music, int(bool(completed)),
         json.dumps(report or {}, ensure_ascii=False, separators=(",", ":"))),
    )
    db.commit()
    return cursor.lastrowid


def get_users_meditation_sessions(user_id):
    """Return a user's meditation sessions, newest first, for dashboard history."""
    return get_db().execute(
        """SELECT id,
                  duration_minutes,
                  music,
                  completed,
                  report_json,
                  datetime(created_at, 'localtime') AS session_time
           FROM meditation_sessions
           WHERE user_id = ?
           ORDER BY datetime(created_at) DESC, id DESC""",
        (int(user_id),),
    ).fetchall()


def get_meditation_report(report_id, user_id):
    """Return a saved meditation report only to its owner."""
    row = get_db().execute(
        """SELECT id, duration_minutes, music, completed,
                  datetime(created_at, 'localtime') AS session_time, report_json
           FROM meditation_sessions WHERE id = ? AND user_id = ?""",
        (int(report_id), int(user_id)),
    ).fetchone()
    if row is None:
        return None
    report = dict(row)
    try:
        report["details"] = json.loads(report.pop("report_json") or "{}")
    except (TypeError, json.JSONDecodeError):
        report["details"] = {}
    return report


def add_yoga_round(user_id, duration_seconds, report=None):
    """Save daily Yoga History totals and one detailed record for this round."""
    db = get_db()
    try:
        existing = db.execute(
            """SELECT MIN(id) AS keep_id, COUNT(*) AS row_count,
                      COALESCE(SUM(rounds), 0) AS rounds,
                      COALESCE(SUM(duration_seconds), 0) AS duration_seconds
               FROM yoga_sessions
               WHERE user_id = ? AND sequence_name = 'Surya Namaskar'
                 AND date(created_at) = date('now')""",
            (int(user_id),),
        ).fetchone()
        if existing["keep_id"] is None:
            db.execute(
                """INSERT INTO yoga_sessions (user_id, sequence_name, rounds, duration_seconds)
                   VALUES (?, 'Surya Namaskar', 1, ?)""",
                (int(user_id), max(0.0, float(duration_seconds))),
            )
        else:
            db.execute(
                """UPDATE yoga_sessions SET rounds = ?, duration_seconds = ? WHERE id = ?""",
                (int(existing["rounds"]) + 1,
                 float(existing["duration_seconds"]) + max(0.0, float(duration_seconds)),
                 int(existing["keep_id"])),
            )
            if existing["row_count"] > 1:
                db.execute(
                    """DELETE FROM yoga_sessions
                       WHERE user_id = ? AND sequence_name = 'Surya Namaskar'
                         AND date(created_at) = date('now') AND id <> ?""",
                    (int(user_id), int(existing["keep_id"])),
                )
        report = report or {}
        cursor = db.execute(
            """INSERT INTO yoga_reports
               (user_id, sequence_name, duration_seconds, completed_postures,
                estimate_percent, tracking_coverage, report_json)
               VALUES (?, 'Surya Namaskar', ?, ?, ?, ?, ?)""",
            (
                int(user_id),
                max(0.0, float(duration_seconds)),
                int(report.get("completed_postures", 0)),
                report.get("estimate_percent"),
                float(report.get("tracking_coverage_percent", 0.0)),
                json.dumps(report, ensure_ascii=False, separators=(",", ":")),
            ),
        )
        report_id = cursor.lastrowid
        db.commit()
        return report_id
    except Exception:
        db.rollback()
        raise


def get_users_yoga_sessions(user_id):
    """Return daily Surya Namaskar totals, newest first."""
    return get_db().execute(
        """SELECT sequence_name, date(created_at) AS session_date,
                  SUM(rounds) AS rounds, SUM(duration_seconds) AS duration_seconds
           FROM yoga_sessions WHERE user_id = ?
           GROUP BY sequence_name, date(created_at)
           ORDER BY date(created_at) DESC, sequence_name ASC""",
        (int(user_id),),
    ).fetchall()


def get_users_yoga_reports(user_id):
    """Return completed round reports newest first for the signed-in user."""
    return get_db().execute(
        """SELECT id, sequence_name, datetime(created_at, 'localtime') AS session_time,
                  duration_seconds, completed_postures, estimate_percent, tracking_coverage
           FROM yoga_reports
           WHERE user_id = ?
           ORDER BY datetime(created_at) DESC, id DESC""",
        (int(user_id),),
    ).fetchall()


def get_yoga_report(report_id, user_id):
    """Return a detailed round report only when it belongs to this user."""
    row = get_db().execute(
        """SELECT id, sequence_name, datetime(created_at, 'localtime') AS session_time,
                  duration_seconds, completed_postures, estimate_percent, tracking_coverage,
                  report_json
           FROM yoga_reports
           WHERE id = ? AND user_id = ?""",
        (int(report_id), int(user_id)),
    ).fetchone()
    if row is None:
        return None
    report = dict(row)
    try:
        report["details"] = json.loads(report.pop("report_json"))
    except (TypeError, json.JSONDecodeError):
        report["details"] = {}
    return report
