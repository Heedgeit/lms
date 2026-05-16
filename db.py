"""
db.py — Database layer for AI-LMS

Tables
──────
users                Core user accounts (students + tutors)
assignments          Assignment metadata + rubric (tutor-owned)
                     Fields: max_submissions, scoring_strategy, min_words, max_words, deadline
submissions          Source-of-truth submission record
submission_results   Flat grading record per submission
submission_contents  Full raw submission text — fetched only on demand

FIXES APPLIED
─────────────
1. Thread-safe: every function opens its own connection via get_db() context manager.
   No more shared global `conn` / `c` — safe for 10+ concurrent Streamlit users.
2. WAL journal mode — allows multiple simultaneous readers and one writer.
3. DB_PATH is read from the DB_PATH env-var (default: "lms.db").
   On Render, set DB_PATH=/data/lms.db to use the persistent disk.
4. Schema init is wrapped in init_db() called once at import time.
"""

import os
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime

# ─── DB path: override with DB_PATH env-var (Render persistent disk) ─────────
DB_PATH = os.getenv("DB_PATH", "lms.db")


# ─── Thread-safe connection factory ──────────────────────────────────────────
@contextmanager
def get_db():
    """
    Yield a fresh SQLite connection for the duration of one logical operation.
    Commits on success, rolls back on any exception, always closes.
    """
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")   # concurrent reads + one writer
    conn.execute("PRAGMA busy_timeout = 10000") # wait up to 10 s on lock
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ═════════════════════════════════════════════════════════════════════════════
# SCHEMA — called once at import time
# ═════════════════════════════════════════════════════════════════════════════

def init_db():
    with get_db() as conn:
        c = conn.cursor()

        c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            name     TEXT NOT NULL,
            email    TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role     TEXT NOT NULL
        )""")

        c.execute("""
        CREATE TABLE IF NOT EXISTS assignments (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            title             TEXT NOT NULL,
            description       TEXT,
            rubric            TEXT NOT NULL,
            tutor_email       TEXT NOT NULL,
            max_submissions   INTEGER NOT NULL DEFAULT 1,
            scoring_strategy  TEXT    NOT NULL DEFAULT 'latest',
            min_words         INTEGER,
            max_words         INTEGER,
            deadline          TEXT
        )""")

        c.execute("""
        CREATE TABLE IF NOT EXISTS submissions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id     INTEGER NOT NULL,
            student_email     TEXT    NOT NULL,
            content           TEXT    NOT NULL,
            result            TEXT    NOT NULL,
            created_at        TEXT    NOT NULL,
            override_score    REAL,
            override_feedback TEXT,
            reviewed_by       TEXT,
            reviewed_at       TEXT,
            FOREIGN KEY (assignment_id) REFERENCES assignments(id)
        )""")

        c.execute("""
        CREATE TABLE IF NOT EXISTS submission_results (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            submission_id       INTEGER NOT NULL UNIQUE,
            assignment_id       INTEGER NOT NULL,
            assignment_title    TEXT    NOT NULL,
            student_email       TEXT    NOT NULL,
            student_name        TEXT    NOT NULL,
            total_score         REAL,
            max_score           REAL,
            criteria_scores     TEXT    NOT NULL,
            criteria_overrides  TEXT,
            ai_feedback         TEXT,
            override_score      REAL,
            override_feedback   TEXT,
            reviewed_by         TEXT,
            submitted_at        TEXT    NOT NULL,
            FOREIGN KEY (submission_id) REFERENCES submissions(id),
            FOREIGN KEY (assignment_id) REFERENCES assignments(id)
        )""")

        c.execute("""
        CREATE TABLE IF NOT EXISTS submission_contents (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            submission_id INTEGER NOT NULL UNIQUE,
            assignment_id INTEGER NOT NULL,
            student_email TEXT    NOT NULL,
            raw_text      TEXT    NOT NULL,
            file_name     TEXT,
            word_count    INTEGER,
            stored_at     TEXT    NOT NULL,
            FOREIGN KEY (submission_id) REFERENCES submissions(id)
        )""")

        # ── Safe migrations (add columns that may not exist in older DBs) ─────
        _migrations = [
            ("submissions",        "override_score",     "REAL"),
            ("submissions",        "override_feedback",  "TEXT"),
            ("submissions",        "reviewed_by",        "TEXT"),
            ("submissions",        "reviewed_at",        "TEXT"),
            ("submission_results", "criteria_overrides", "TEXT"),
            ("submission_results", "override_score",     "REAL"),
            ("submission_results", "override_feedback",  "TEXT"),
            ("submission_results", "reviewed_by",        "TEXT"),
            ("assignments",        "max_submissions",    "INTEGER NOT NULL DEFAULT 1"),
            ("assignments",        "scoring_strategy",   "TEXT NOT NULL DEFAULT 'latest'"),
            ("assignments",        "min_words",          "INTEGER"),
            ("assignments",        "max_words",          "INTEGER"),
            ("assignments",        "deadline",           "TEXT"),
        ]
        for tbl, col, col_type in _migrations:
            try:
                c.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {col_type}")
            except sqlite3.OperationalError:
                pass  # column already exists


init_db()


# ═════════════════════════════════════════════════════════════════════════════
# USERS
# ═════════════════════════════════════════════════════════════════════════════

def create_user(name: str, email: str, password: str, role: str):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO users (name, email, password, role) VALUES (?, ?, ?, ?)",
            (name, email, password, role)
        )


def get_user_by_email(email: str) -> dict | None:
    with get_db() as conn:
        c = conn.cursor()
        c.execute(
            "SELECT id, name, email, password, role FROM users WHERE email = ?",
            (email,)
        )
        row = c.fetchone()
    if row:
        return {"id": row[0], "name": row[1], "email": row[2],
                "password": row[3], "role": row[4]}
    return None


def get_all_users() -> list[dict]:
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT id, name, email, role FROM users ORDER BY name")
        rows = c.fetchall()
    return [{"id": r[0], "name": r[1], "email": r[2], "role": r[3]} for r in rows]


def delete_user(email: str):
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT id FROM submissions WHERE student_email = ?", (email,))
        sub_ids = [r[0] for r in c.fetchall()]
        for sid in sub_ids:
            c.execute("DELETE FROM submission_results  WHERE submission_id = ?", (sid,))
            c.execute("DELETE FROM submission_contents WHERE submission_id = ?", (sid,))
        c.execute("DELETE FROM submissions WHERE student_email = ?", (email,))
        c.execute("DELETE FROM users       WHERE email = ?",         (email,))


# ═════════════════════════════════════════════════════════════════════════════
# ASSIGNMENTS
# ═════════════════════════════════════════════════════════════════════════════

def _row_to_assignment(r) -> dict:
    return {
        "id":               r[0],
        "title":            r[1],
        "description":      r[2],
        "rubric":           json.loads(r[3]),
        "tutor_email":      r[4],
        "max_submissions":  int(r[5]) if r[5] is not None else 1,
        "scoring_strategy": r[6] if r[6] is not None else "latest",
        "min_words":        r[7],
        "max_words":        r[8],
        "deadline":         r[9],
    }

_ASGN_COLS = (
    "id, title, description, rubric, tutor_email, "
    "max_submissions, scoring_strategy, min_words, max_words, deadline"
)


def create_assignment(
    title: str,
    description: str,
    rubric: list,
    tutor_email: str,
    max_submissions: int = 1,
    scoring_strategy: str = "latest",
    min_words: int | None = None,
    max_words: int | None = None,
    deadline: str | None = None,
):
    with get_db() as conn:
        conn.execute(
            f"""INSERT INTO assignments
               (title, description, rubric, tutor_email,
                max_submissions, scoring_strategy, min_words, max_words, deadline)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (title, description, json.dumps(rubric), tutor_email,
             max_submissions, scoring_strategy, min_words, max_words, deadline)
        )


def update_assignment(
    assignment_id: int,
    title: str,
    description: str,
    rubric: list,
    max_submissions: int = 1,
    scoring_strategy: str = "latest",
    min_words: int | None = None,
    max_words: int | None = None,
    deadline: str | None = None,
):
    with get_db() as conn:
        conn.execute(
            """UPDATE assignments
               SET title = ?, description = ?, rubric = ?,
                   max_submissions = ?, scoring_strategy = ?,
                   min_words = ?, max_words = ?, deadline = ?
               WHERE id = ?""",
            (title, description, json.dumps(rubric),
             max_submissions, scoring_strategy,
             min_words, max_words, deadline,
             assignment_id)
        )


def get_all_assignments() -> list[dict]:
    with get_db() as conn:
        c = conn.cursor()
        c.execute(f"SELECT {_ASGN_COLS} FROM assignments")
        rows = c.fetchall()
    return [_row_to_assignment(r) for r in rows]


def get_assignments_by_tutor(tutor_email: str) -> list[dict]:
    with get_db() as conn:
        c = conn.cursor()
        c.execute(
            f"SELECT {_ASGN_COLS} FROM assignments WHERE tutor_email = ?",
            (tutor_email,)
        )
        rows = c.fetchall()
    return [_row_to_assignment(r) for r in rows]


def get_assignment_by_id(assignment_id: int) -> dict | None:
    with get_db() as conn:
        c = conn.cursor()
        c.execute(
            f"SELECT {_ASGN_COLS} FROM assignments WHERE id = ?",
            (assignment_id,)
        )
        row = c.fetchone()
    return _row_to_assignment(row) if row else None


def delete_assignment(assignment_id: int):
    with get_db() as conn:
        c = conn.cursor()
        c.execute("SELECT id FROM submissions WHERE assignment_id = ?", (assignment_id,))
        sub_ids = [r[0] for r in c.fetchall()]
        for sid in sub_ids:
            c.execute("DELETE FROM submission_results  WHERE submission_id = ?", (sid,))
            c.execute("DELETE FROM submission_contents WHERE submission_id = ?", (sid,))
        c.execute("DELETE FROM submissions WHERE assignment_id = ?", (assignment_id,))
        c.execute("DELETE FROM assignments WHERE id = ?",            (assignment_id,))


# ═════════════════════════════════════════════════════════════════════════════
# SUBMISSION GUARD HELPERS
# ═════════════════════════════════════════════════════════════════════════════

def count_student_submissions(assignment_id: int, student_email: str) -> int:
    with get_db() as conn:
        c = conn.cursor()
        c.execute(
            "SELECT COUNT(*) FROM submissions WHERE assignment_id = ? AND student_email = ?",
            (assignment_id, student_email)
        )
        return c.fetchone()[0]


def student_has_reviewed_submission(assignment_id: int, student_email: str) -> bool:
    with get_db() as conn:
        c = conn.cursor()
        c.execute(
            """SELECT COUNT(*) FROM submissions
               WHERE assignment_id = ? AND student_email = ?
                 AND reviewed_by IS NOT NULL""",
            (assignment_id, student_email)
        )
        return c.fetchone()[0] > 0


def validate_submission(
    assignment: dict,
    student_email: str,
    word_count: int,
) -> list[str]:
    """
    Run all pre-submission checks. Returns a list of error strings (empty = OK).
    Checks: deadline, reviewed-lock, max-submissions, word-count bounds.
    """
    errors: list[str] = []
    now = datetime.utcnow()

    # 1. Deadline
    if assignment.get("deadline"):
        try:
            deadline_dt = datetime.fromisoformat(assignment["deadline"])
            if now > deadline_dt:
                errors.append(
                    f"The submission deadline passed on "
                    f"{deadline_dt.strftime('%d %b %Y, %H:%M')} UTC."
                )
        except ValueError:
            pass

    # 2. Reviewed lock
    if student_has_reviewed_submission(assignment["id"], student_email):
        errors.append(
            "Your submission has already been reviewed by a tutor. "
            "No further submissions are allowed."
        )

    # 3. Max submissions
    used    = count_student_submissions(assignment["id"], student_email)
    allowed = int(assignment.get("max_submissions") or 1)
    if used >= allowed:
        errors.append(
            f"You have used all {allowed} allowed submission(s) for this assignment."
        )

    # 4. Word count
    min_w = assignment.get("min_words")
    max_w = assignment.get("max_words")
    if min_w and word_count < min_w:
        errors.append(
            f"Your submission is too short — {word_count} words "
            f"(minimum required: {min_w})."
        )
    if max_w and word_count > max_w:
        errors.append(
            f"Your submission is too long — {word_count} words "
            f"(maximum allowed: {max_w})."
        )

    return errors


# ═════════════════════════════════════════════════════════════════════════════
# SUBMISSIONS — write path
# ═════════════════════════════════════════════════════════════════════════════

def create_submission(
    assignment_id: int,
    student_email: str,
    content: str,
    result: dict,
    file_name: str | None = None,
) -> int:
    now = datetime.utcnow().isoformat()

    with get_db() as conn:
        c = conn.cursor()

        c.execute(
            """INSERT INTO submissions
               (assignment_id, student_email, content, result, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (assignment_id, student_email, content, json.dumps(result), now)
        )
        submission_id = c.lastrowid

        c.execute(
            """INSERT INTO submission_contents
               (submission_id, assignment_id, student_email,
                raw_text, file_name, word_count, stored_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (submission_id, assignment_id, student_email,
             content, file_name, len(content.split()) if content else 0, now)
        )

        _insert_result_record(c, submission_id, assignment_id, student_email, result, now)

    return submission_id


def _insert_result_record(
    c: sqlite3.Cursor,
    submission_id: int,
    assignment_id: int,
    student_email: str,
    result: dict,
    submitted_at: str,
):
    """Internal helper — must be called inside an open get_db() context."""
    c.execute("SELECT title, rubric FROM assignments WHERE id = ?", (assignment_id,))
    row = c.fetchone()
    assignment_title = row[0] if row else "Unknown"
    rubric           = json.loads(row[1]) if row else []

    c.execute("SELECT name FROM users WHERE email = ?", (student_email,))
    name_row     = c.fetchone()
    student_name = name_row[0] if name_row else student_email

    max_score = sum(cr.get("marks", 0) for cr in rubric if isinstance(cr, dict))
    rubric_map = {
        cr.get("criterion", "").strip().lower(): cr.get("marks", 0)
        for cr in rubric if isinstance(cr, dict)
    }

    raw_breakdown   = result.get("breakdown", []) or []
    criteria_scores = []

    for entry in raw_breakdown:
        if not isinstance(entry, dict):
            continue
        crit_name = entry.get("criterion", "").strip()

        awarded = entry.get("awarded_marks")
        if awarded is None:
            awarded = (entry.get("marks_awarded")
                    or entry.get("score")
                    or entry.get("awarded")
                    or entry.get("marks"))
        try:
            awarded = float(awarded) if awarded is not None else 0.0
        except (TypeError, ValueError):
            awarded = 0.0

        max_for_crit = entry.get("max_marks")
        if max_for_crit is None:
            max_for_crit = rubric_map.get(crit_name.lower())
        try:
            max_for_crit = float(max_for_crit) if max_for_crit is not None else None
        except (TypeError, ValueError):
            max_for_crit = None

        criteria_scores.append({
            "criterion":    crit_name,
            "awarded":      awarded,
            "max":          max_for_crit,
            "justification": entry.get("justification", entry.get("feedback", "")),
        })

    c.execute(
        """INSERT OR REPLACE INTO submission_results
           (submission_id, assignment_id, assignment_title,
            student_email, student_name,
            total_score, max_score,
            criteria_scores, criteria_overrides,
            ai_feedback, submitted_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            submission_id, assignment_id, assignment_title,
            student_email, student_name,
            result.get("total_score"),
            max_score or None,
            json.dumps(criteria_scores),
            json.dumps({}),
            result.get("feedback", ""),
            submitted_at,
        )
    )


# ═════════════════════════════════════════════════════════════════════════════
# SUBMISSIONS — read path (student)
# ═════════════════════════════════════════════════════════════════════════════

def get_student_submissions(student_email: str) -> list[dict]:
    with get_db() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT sr.submission_id, sr.assignment_title,
                   sr.total_score, sr.max_score,
                   sr.criteria_scores, sr.criteria_overrides,
                   sr.ai_feedback,
                   sr.override_score, sr.override_feedback, sr.reviewed_by,
                   sr.submitted_at, sr.assignment_id
            FROM submission_results sr
            WHERE sr.student_email = ?
            ORDER BY sr.submitted_at DESC
        """, (student_email,))
        rows = c.fetchall()
    return [
        {
            "id":                 r[0],
            "assignment":         r[1],
            "total_score":        r[2],
            "max_score":          r[3],
            "criteria_scores":    json.loads(r[4]),
            "criteria_overrides": json.loads(r[5]) if r[5] else {},
            "ai_feedback":        r[6],
            "override_score":     r[7],
            "override_feedback":  r[8],
            "reviewed_by":        r[9],
            "date":               r[10],
            "assignment_id":      r[11],
        }
        for r in rows
    ]


# ═════════════════════════════════════════════════════════════════════════════
# SUBMISSIONS — read path (tutor)
# ═════════════════════════════════════════════════════════════════════════════

def get_submissions_by_assignment(assignment_id: int) -> list[dict]:
    with get_db() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT submission_id, student_email, student_name,
                   total_score, max_score,
                   criteria_scores, criteria_overrides,
                   ai_feedback,
                   override_score, override_feedback, reviewed_by,
                   submitted_at
            FROM submission_results
            WHERE assignment_id = ?
            ORDER BY submitted_at DESC
        """, (assignment_id,))
        rows = c.fetchall()
    return [
        {
            "id":                 r[0],
            "student_email":      r[1],
            "student_name":       r[2],
            "total_score":        r[3],
            "max_score":          r[4],
            "criteria_scores":    json.loads(r[5]),
            "criteria_overrides": json.loads(r[6]) if r[6] else {},
            "ai_feedback":        r[7],
            "override_score":     r[8],
            "override_feedback":  r[9],
            "reviewed_by":        r[10],
            "date":               r[11],
        }
        for r in rows
    ]


def get_submission_content(submission_id: int) -> dict | None:
    with get_db() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT submission_id, student_email, raw_text, file_name, word_count, stored_at
            FROM submission_contents WHERE submission_id = ?
        """, (submission_id,))
        row = c.fetchone()
    if row:
        return {"submission_id": row[0], "student_email": row[1],
                "raw_text": row[2], "file_name": row[3],
                "word_count": row[4], "stored_at": row[5]}
    return None


def get_all_results_by_assignment(assignment_id: int) -> list[dict]:
    with get_db() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT student_name, student_email,
                   total_score, max_score,
                   override_score, reviewed_by, submitted_at
            FROM submission_results
            WHERE assignment_id = ?
            ORDER BY COALESCE(override_score, total_score) DESC
        """, (assignment_id,))
        rows = c.fetchall()
    return [
        {
            "student_name":    r[0],
            "student_email":   r[1],
            "total_score":     r[2],
            "max_score":       r[3],
            "override_score":  r[4],
            "reviewed_by":     r[5],
            "submitted_at":    r[6],
            "effective_score": r[4] if r[4] is not None else r[2],
        }
        for r in rows
    ]


# ═════════════════════════════════════════════════════════════════════════════
# SUBMISSIONS — update path (tutor override)
# ═════════════════════════════════════════════════════════════════════════════

def update_submission_review(
    submission_id: int,
    override_score: float,
    override_feedback: str,
    reviewed_by: str,
    criteria_overrides: dict | None = None,
):
    now = datetime.utcnow().isoformat()
    with get_db() as conn:
        conn.execute(
            """UPDATE submissions
               SET override_score = ?, override_feedback = ?,
                   reviewed_by = ?, reviewed_at = ?
               WHERE id = ?""",
            (override_score, override_feedback, reviewed_by, now, submission_id)
        )
        conn.execute(
            """UPDATE submission_results
               SET override_score = ?, override_feedback = ?,
                   reviewed_by = ?, criteria_overrides = ?
               WHERE submission_id = ?""",
            (override_score, override_feedback, reviewed_by,
             json.dumps(criteria_overrides or {}), submission_id)
        )


# ═════════════════════════════════════════════════════════════════════════════
# DATABASE MANAGEMENT
# ═════════════════════════════════════════════════════════════════════════════

def reset_database():
    with get_db() as conn:
        for tbl in ("submission_contents", "submission_results",
                    "submissions", "assignments", "users"):
            conn.execute(f"DROP TABLE IF EXISTS {tbl}")

    # Re-initialise from scratch
    init_db()
