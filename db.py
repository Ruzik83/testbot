
from __future__ import annotations

import sqlite3
import os
import json
import logging
from contextlib import contextmanager, closing
from typing import Optional, List, Dict, Any, Tuple, Iterable
from datetime import datetime

# -------------------------
# Configuration defaults
# -------------------------
# You can override DB_FILE by exporting environment variable or in config.py
DB_FILE = os.environ.get("DB_FILE", "bot.db")
GROUP_MAX_USERS_DEFAULT = int(os.environ.get("GROUP_MAX_USERS_DEFAULT", "20"))

# Ensure DB directory exists if DB_FILE contains directories
_db_dir = os.path.dirname(DB_FILE)
if _db_dir and not os.path.exists(_db_dir):
    os.makedirs(_db_dir, exist_ok=True)

# Setup logger for this module
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("db")

# -------------------------
# Connection helpers
# -------------------------
def get_connection() -> sqlite3.Connection:
    """
    Return a new SQLite connection configured for the application.
    check_same_thread=False allows connections to be used across threads,
    which is a practical choice for small bots using python-telegram-bot polling.
    """
    conn = sqlite3.connect(DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # enforce foreign keys
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def add_result(user_id, test_id, score, total):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO results (user_id, test_id, score, total, created_at) VALUES (?, ?, ?, ?, datetime('now'))",
        (user_id, test_id, score, total)
    )
    conn.commit()
    conn.close()


@contextmanager
def get_cursor(commit: bool = False):
    """
    Context manager that yields a cursor and closes the connection after use.
    If commit=True then commits at the end; on exception rolls back.
    """
    conn = get_connection()
    cur = conn.cursor()
    try:
        yield cur
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def get_user_group(user_id: int):
    """Foydalanuvchining oldingi guruhini aniqlaydi (agar bo‘lsa)."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT links.group_type, links.url
            FROM results
            JOIN links ON results.group_id = links.id
            WHERE results.user_id = ?
            ORDER BY results.id DESC
            LIMIT 1
        """, (user_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_group(user_id: int):
    """Foydalanuvchining allaqachon qaysi guruhda ekanini tekshiradi."""
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("""
            SELECT links.group_type, links.url
            FROM results
            JOIN links ON results.group_id = links.id
            WHERE results.user_id = ?
            ORDER BY results.id DESC
            LIMIT 1
        """, (user_id,))
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def execute_query(query: str, params: Tuple = (), fetchone: bool = False, fetchall: bool = False, commit: bool = False):
    """
    Generic helper for executing SQL queries.
    Returns rows or single row depending on flags.
    """
    with get_cursor(commit=commit) as cur:
        cur.execute(query, params)
        if fetchone:
            return cur.fetchone()
        if fetchall:
            return cur.fetchall()
    return None

# -------------------------
# Schema definitions
# -------------------------
# Keep CREATE TABLE statements idempotent (IF NOT EXISTS)
SCHEMA_QUERIES: List[str] = [
    """
    CREATE TABLE IF NOT EXISTS tests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        test_id INTEGER NOT NULL,
        question TEXT NOT NULL,
        option_a TEXT,
        option_b TEXT,
        option_c TEXT,
        option_d TEXT,
        correct TEXT,
        created_at TEXT DEFAULT (datetime('now')),
        FOREIGN KEY (test_id) REFERENCES tests(id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS links (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        group_type TEXT NOT NULL,
        url TEXT NOT NULL,
        max_users INTEGER,
        current_users INTEGER DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        full_name TEXT,
        username TEXT,
        phone TEXT,
        score INTEGER DEFAULT 0,
        group_type TEXT,
        link_id INTEGER
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        score INTEGER,
        total INTEGER,
        link_id INTEGER,
        created_at TEXT DEFAULT (datetime('now'))
    )
    """
]

DB_PATH = "bot.db"

def get_conn():
    """SQLite bilan ulanishni yaratadi."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

# -------------------------
# Initialization & migrations
# -------------------------
def init_db():
    conn = get_conn()
    cur = conn.cursor()

    # Tests jadvali
    cur.execute('''
        CREATE TABLE IF NOT EXISTS tests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # Results jadvali — test_id bilan birga!
    cur.execute('''
        CREATE TABLE IF NOT EXISTS results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            test_id INTEGER NOT NULL,
            score INTEGER,
            total INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(test_id) REFERENCES tests(id)
        )
    ''')

    conn.commit()
    conn.close()

def migrate_add_created_at():
    """
    Add created_at column to tests table if missing.
    Safe to call repeatedly.
    """
    try:
        cols = execute_query("PRAGMA table_info(tests)", fetchall=True) or []
        colnames = [c["name"] for c in cols]
        if "created_at" not in colnames:
            execute_query("ALTER TABLE tests ADD COLUMN created_at TEXT DEFAULT (datetime('now'))", commit=True)
            logger.info("Added 'created_at' to tests table.")
    except Exception as e:
        logger.info("Migration: created_at check/alter skipped or failed: %s", e)

def migrate_add_phone_column():
    """
    Add phone column to users table if missing.
    """
    try:
        cols = execute_query("PRAGMA table_info(users)", fetchall=True) or []
        colnames = [c["name"] for c in cols]
        if "phone" not in colnames:
            execute_query("ALTER TABLE users ADD COLUMN phone TEXT", commit=True)
            logger.info("Added 'phone' column to users table.")
    except Exception as e:
        logger.info("Migration: phone column check skipped or failed: %s", e)

# -------------------------
# Tests CRUD
# -------------------------
def add_test(name: str) -> int:
    """
    Insert a new test. Returns created test id.
    """
    if not name or not name.strip():
        raise ValueError("Test name cannot be empty")
    with get_cursor(commit=True) as cur:
        cur.execute("INSERT INTO tests (name) VALUES (?)", (name.strip(),))
        return cur.lastrowid

def get_test(test_id: int) -> Optional[Dict[str, Any]]:
    row = execute_query("SELECT * FROM tests WHERE id=?", (test_id,), fetchone=True)
    return dict(row) if row else None

def list_tests() -> List[Dict[str, Any]]:
    rows = execute_query("SELECT id, name, created_at FROM tests ORDER BY id", fetchall=True) or []
    return [dict(r) for r in rows]

def delete_test(test_id: int):
    execute_query("DELETE FROM tests WHERE id=?", (test_id,), commit=True)

def rename_test(test_id: int, new_name: str):
    if not new_name or not new_name.strip():
        raise ValueError("New name cannot be empty")
    execute_query("UPDATE tests SET name=? WHERE id=?", (new_name.strip(), test_id), commit=True)

# -------------------------
# Questions CRUD
# -------------------------
def add_question(test_id: int, question: str, option_a: Optional[str] = None, option_b: Optional[str] = None,
                 option_c: Optional[str] = None, option_d: Optional[str] = None, correct: Optional[str] = None) -> int:
    """
    Add a question to a test. 'correct' can be 'A'/'B'/'C'/'D' or None.
    """
    if not question or not question.strip():
        raise ValueError("Question text cannot be empty")
    if correct is not None:
        c = str(correct).strip().upper()
        if c not in ("A", "B", "C", "D"):
            raise ValueError("correct must be one of A/B/C/D or None")
        correct = c
    with get_cursor(commit=True) as cur:
        cur.execute(
            "INSERT INTO questions (test_id, question, option_a, option_b, option_c, option_d, correct) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (test_id, question.strip(), option_a, option_b, option_c, option_d, correct)
        )
        return cur.lastrowid

def get_question(question_id: int) -> Optional[Dict[str, Any]]:
    row = execute_query("SELECT * FROM questions WHERE id=?", (question_id,), fetchone=True)
    return dict(row) if row else None

def get_questions(test_id: int) -> List[Dict[str, Any]]:
    rows = execute_query("SELECT * FROM questions WHERE test_id=? ORDER BY id", (test_id,), fetchall=True) or []
    return [dict(r) for r in rows]

def update_question(question_id: int, **fields) -> bool:
    """
    Update allowed fields for a question. Allowed: question, option_a, option_b, option_c, option_d, correct
    Returns True if updated.
    """
    allowed = {"question", "option_a", "option_b", "option_c", "option_d", "correct"}
    updates: List[str] = []
    params: List[Any] = []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "correct" and v is not None:
            vv = str(v).strip().upper()
            if vv not in ("A", "B", "C", "D"):
                raise ValueError("correct must be A/B/C/D")
            v = vv
        updates.append(f"{k}=?")
        params.append(v)
    if not updates:
        return False
    params.append(question_id)
    execute_query(f"UPDATE questions SET {', '.join(updates)} WHERE id=?", tuple(params), commit=True)
    return True

def delete_question(question_id: int):
    execute_query("DELETE FROM questions WHERE id=?", (question_id,), commit=True)

def count_questions(test_id: int) -> int:
    row = execute_query("SELECT COUNT(*) AS cnt FROM questions WHERE test_id=?", (test_id,), fetchone=True)
    return int(row["cnt"]) if row else 0

# -------------------------
# Links / Groups
# -------------------------
def add_link(group_type: str, url: str, max_users: Optional[int] = None) -> int:
    if not group_type or not url:
        raise ValueError("group_type and url required")
    maxu = int(max_users) if max_users is not None else GROUP_MAX_USERS_DEFAULT
    with get_cursor(commit=True) as cur:
        cur.execute("INSERT INTO links (group_type, url, max_users) VALUES (?, ?, ?)", (group_type.upper(), url, maxu))
        return cur.lastrowid

def delete_link(link_id: int):
    execute_query("DELETE FROM links WHERE id=?", (link_id,), commit=True)

def list_links(group_prefix: Optional[str] = None) -> List[Dict[str, Any]]:
    if group_prefix:
        rows = execute_query("SELECT * FROM links WHERE group_type LIKE ? ORDER BY id", (group_prefix + "%",), fetchall=True) or []
    else:
        rows = execute_query("SELECT * FROM links ORDER BY id", fetchall=True) or []
    return [dict(r) for r in rows]

def get_available_group_link(group_letter: str):
    """Return first available group link with free slots."""
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM links WHERE group_type LIKE ? AND current_users < max_users ORDER BY id ASC LIMIT 1",
        (group_letter + "%",)
    )
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None


def increment_link_users(link_id: int):
    execute_query("UPDATE links SET current_users = current_users + 1 WHERE id=?", (link_id,), commit=True)

def create_group_if_needed(group_letter: str) -> Optional[Dict[str, Any]]:
    """
    If no available link for group_letter (A/B), create a new group like A1, A2...
    Returns created link row as dict.
    """
    conn = get_connection()
    cur = conn.cursor()
    try:
        cur.execute("SELECT group_type FROM links WHERE group_type LIKE ? ORDER BY id DESC", (group_letter + "%",))
        rows = cur.fetchall()
        if rows:
            last = rows[0]["group_type"]
            try:
                num = int(last[1:]) + 1
            except Exception:
                num = 1
        else:
            num = 1

        while True:
            new_name = f"{group_letter}{num}"
            cur.execute("SELECT id FROM links WHERE group_type=?", (new_name,))
            if cur.fetchone():
                num += 1
                continue
            url = f"https://t.me/{new_name}_group"
            cur.execute("INSERT INTO links (group_type, url, max_users, current_users) VALUES (?, ?, ?, 0)",
                        (new_name, url, GROUP_MAX_USERS_DEFAULT))
            conn.commit()
            cur.execute("SELECT * FROM links WHERE group_type=?", (new_name,))
            created = cur.fetchone()
            return dict(created) if created else None
    finally:
        conn.close()

# -------------------------
# Users / Results
# -------------------------
def add_user_if_not_exists(user_id: int, full_name: str = "", username: Optional[str] = None, phone: Optional[str] = None) -> bool:
    """
    Add user if not exists. If exists, fills missing fields only when provided.
    Returns True if user was created, False if already existed.
    """
    with get_cursor(commit=True) as cur:
        cur.execute("SELECT id, phone, full_name, username FROM users WHERE id=?", (user_id,))
        existing = cur.fetchone()
        if not existing:
            cur.execute(
                "INSERT INTO users (id, full_name, username, phone, score, group_type, link_id) VALUES (?, ?, ?, ?, 0, ?, ?)",
                (user_id, full_name or None, username or None, phone or None, None, None)
            )
            return True
        else:
            updates = []
            params = []
            if phone and not existing["phone"]:
                updates.append("phone=?"); params.append(phone)
            if full_name and not existing["full_name"]:
                updates.append("full_name=?"); params.append(full_name)
            if username and not existing["username"]:
                updates.append("username=?"); params.append(username)
            if updates:
                params.append(user_id)
                cur.execute(f"UPDATE users SET {', '.join(updates)} WHERE id=?", tuple(params))
            return False

def update_user_phone(user_id: int, phone: str):
    execute_query("UPDATE users SET phone=? WHERE id=?", (phone, user_id), commit=True)

def update_user_group_and_score(user_id: int, group_type: Optional[str] = None, score: Optional[int] = None, link_id: Optional[int] = None):
    updates = []
    params = []
    if group_type is not None:
        updates.append("group_type=?"); params.append(group_type)
    if score is not None:
        updates.append("score=?"); params.append(score)
    if link_id is not None:
        updates.append("link_id=?"); params.append(link_id)
    if updates:
        params.append(user_id)
        execute_query(f"UPDATE users SET {', '.join(updates)} WHERE id=?", tuple(params), commit=True)

def save_result(user_id: int, test_id: int, score: int, total: Optional[int] = None, link_id: Optional[int] = None):
    execute_query(
        "INSERT INTO results (user_id, test_id, score, total, link_id) VALUES (?, ?, ?, ?, ?)",
        (user_id, test_id, score, total, link_id),
        commit=True
    )
    # Keep a denormalized latest score in users table for quick access
    execute_query("UPDATE users SET score=? WHERE id=?", (score, user_id), commit=True)

def get_group_link_by_name(group_name: str):
    """Admin kiritgan guruh linkini bazadan olib keladi."""
    row = execute_query("SELECT url FROM links WHERE group_type=?", (group_name,), fetchone=True)
    return row["url"] if row else None



def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    row = execute_query("SELECT * FROM users WHERE id=?", (user_id,), fetchone=True)
    return dict(row) if row else None

def list_results(user_id):
    conn = get_conn()
    cur = conn.cursor()
    cur.execute('''
        SELECT r.id, t.name AS test_name, r.score, r.total, r.created_at
        FROM results r
        JOIN tests t ON r.test_id = t.id
        WHERE r.user_id = ?
        ORDER BY r.created_at DESC
    ''', (user_id,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def get_latest_result_for_user(user_id: int) -> Optional[Dict[str, Any]]:
    row = execute_query("SELECT * FROM results WHERE user_id=? ORDER BY id DESC LIMIT 1", (user_id,), fetchone=True)
    return dict(row) if row else None

# -------------------------
# Utility / Admin queries
# -------------------------
def list_all_tests_with_counts() -> List[Dict[str, Any]]:
    rows = execute_query(
        "SELECT t.id, t.name, COUNT(q.id) as qcount FROM tests t LEFT JOIN questions q ON q.test_id=t.id GROUP BY t.id ORDER BY t.id",
        fetchall=True
    ) or []
    return [{"id": r["id"], "name": r["name"], "qcount": r["qcount"]} for r in rows]

def get_test_name(test_id: int) -> Optional[str]:
    row = execute_query("SELECT name FROM tests WHERE id=?", (test_id,), fetchone=True)
    return row["name"] if row else None

def export_test_to_dict(test_id: int) -> Optional[Dict[str, Any]]:
    t = get_test(test_id)
    if not t:
        return None
    qs = execute_query("SELECT * FROM questions WHERE test_id=? ORDER BY id", (test_id,), fetchall=True) or []
    questions = [dict(r) for r in qs]
    return {"test": t, "questions": questions}

def import_test_from_dict(data: Dict[str, Any], overwrite: bool = False) -> int:
    test = data.get("test")
    questions = data.get("questions", [])
    if not test or not test.get("name"):
        raise ValueError("Invalid test dict")
    if overwrite and test.get("id"):
        delete_test(int(test.get("id")))
    tid = add_test(test.get("name"))
    for question in questions:
        add_question(tid, question.get("question"), question.get("option_a"), question.get("option_b"),
                     question.get("option_c"), question.get("option_d"), question.get("correct"))
    return tid

def export_all_tests_to_file(path: str) -> None:
    tests = list_tests()
    data = []
    for t in tests:
        tid = t["id"]
        d = export_test_to_dict(tid)
        if d:
            data.append(d)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def import_tests_from_file(path: str, overwrite: bool = False) -> List[int]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    created = []
    for item in data:
        tid = import_test_from_dict(item, overwrite=overwrite)
        created.append(tid)
    return created

def get_group_link_by_name(group_name: str):
    """Admin kiritgan guruh linkini bazadan olib keladi."""
    row = execute_query("SELECT link FROM groups WHERE name=?", (group_name,), fetchone=True)
    return row[0] if row else None


# -------------------------
# Stats & leaderboards
# -------------------------
def leaderboard(limit: int = 10) -> List[Dict[str, Any]]:
    """
    Return top users by 'score' column stored in users table.
    """
    rows = execute_query("SELECT id AS user_id, full_name, username, phone, score FROM users ORDER BY score DESC LIMIT ?", (limit,), fetchall=True) or []
    return [dict(r) for r in rows]

def average_score_overall() -> float:
    row = execute_query("SELECT AVG(score * 1.0 / total) AS avg_ratio FROM results WHERE total > 0", fetchone=True)
    if not row or row["avg_ratio"] is None:
        return 0.0
    return float(row["avg_ratio"])

def results_count() -> int:
    row = execute_query("SELECT COUNT(*) AS cnt FROM results", fetchone=True)
    return int(row["cnt"]) if row else 0

# -------------------------
# Maintenance utilities
# -------------------------
def vacuum_db():
    execute_query("VACUUM", commit=True)
    logger.info("Performed VACUUM on database.")

def drop_all_tables(confirm: bool = False):
    """
    DANGEROUS! Drops all tables. Use only for testing.
    """
    if not confirm:
        raise RuntimeError("drop_all_tables requires confirm=True")
    with get_cursor(commit=True) as cur:
        cur.execute("DROP TABLE IF EXISTS results")
        cur.execute("DROP TABLE IF EXISTS users")
        cur.execute("DROP TABLE IF EXISTS links")
        cur.execute("DROP TABLE IF EXISTS questions")
        cur.execute("DROP TABLE IF EXISTS tests")
    logger.warning("All tables dropped (confirm=True).")

# -------------------------
# Debugging / self-test helpers
# -------------------------
def _self_test_create_sample():
    logger.info("Creating sample data in DB for testing.")
    # create a test and questions
    tid = add_test("Sample Math Test")
    add_question(tid, "What is 2+2?", "1", "2", "3", "4", "D")
    add_question(tid, "Capital of France?", "Berlin", "Madrid", "Paris", "Rome", "C")
    # create a link
    lid = add_link("A1", "https://t.me/A1_group", max_users=50)
    # add a user
    add_user_if_not_exists(12345, "Test User", "testuser", "+998901234567")
    # save a result
    save_result(12345, 2, total=2, link_id=lid)
    logger.info("Sample data created.")

# -------------------------
# Module init (safe)
# -------------------------
# Initialize DB when module imported — acceptable for small bots.
# If you do not want auto-init, comment out init_db() and call it explicitly in bot startup.
try:
    init_db()
except Exception as e:
    logger.exception("Failed to initialize DB on import: %s", e)

# -------------------------
# Example CLI helpers (optional)
# -------------------------
def _print_tables_summary():
    """
    Print a compact summary of counts for quick CLI inspection.
    """
    try:
        with get_cursor() as cur:
            cur.execute("SELECT COUNT(*) AS c FROM tests"); tests_c = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM questions"); q_c = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM users"); u_c = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(*) AS c FROM results"); r_c = cur.fetchone()["c"]
        logger.info("DB Summary: tests=%s, questions=%s, users=%s, results=%s", tests_c, q_c, u_c, r_c)
    except Exception as e:
        logger.exception("Error printing DB summary: %s", e)

# If executed directly, run a tiny demo (do not run in production)
if __name__ == "__main__":
    print("Running db.py self-check...")
    init_db()
    _self_test_create_sample()
    _print_tables_summary()
    print("Done. DB file:", DB_FILE)
