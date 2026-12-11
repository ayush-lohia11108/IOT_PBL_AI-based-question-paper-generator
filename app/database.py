"""SQLite database setup, schema (Report Section 9), and seed data."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "question_paper.db"


def get_db_path() -> Path:
    """Return the configured SQLite database path."""
    env_path = os.environ.get("QPG_DB_PATH")
    if env_path:
        return Path(env_path)
    return DEFAULT_DB_PATH


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored salt$digest string."""
    if "$" not in stored_hash:
        return False
    salt, expected = stored_hash.split("$", 1)
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return hmac.compare_digest(actual, expected)


@contextmanager
def get_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row factory and foreign keys enabled."""
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS Users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('teacher', 'student')),
    email TEXT NOT NULL UNIQUE,
    password TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS Questions (
    question_id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL,
    topic TEXT NOT NULL,
    marks INTEGER NOT NULL CHECK (marks > 0),
    difficulty TEXT NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard')),
    question_text TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '[]',
    answer TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS Papers (
    paper_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    total_marks INTEGER NOT NULL CHECK (total_marks > 0),
    difficulty_mix TEXT NOT NULL,
    question_ids_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'approved')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS Schedules (
    schedule_id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    FOREIGN KEY (paper_id) REFERENCES Papers(paper_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS Results (
    result_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    paper_id INTEGER NOT NULL,
    answers_json TEXT NOT NULL DEFAULT '{}',
    score INTEGER NOT NULL DEFAULT 0,
    max_marks INTEGER NOT NULL DEFAULT 0,
    submitted_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (paper_id) REFERENCES Papers(paper_id) ON DELETE CASCADE,
    UNIQUE (user_id, paper_id)
);
"""


SEED_QUESTIONS = [
    # Number Systems & Boolean Logic (Easy)
    ("Digital Electronics and IoT Systems", "Number Systems & Boolean Logic", 2, "easy",
     "What is the binary equivalent of the decimal number 13?",
     ["1011", "1101", "1110", "1001"], "1101"),
    ("Digital Electronics and IoT Systems", "Number Systems & Boolean Logic", 2, "easy",
     "Which logic gate outputs HIGH (1) only when all its inputs are HIGH (1)?",
     ["OR Gate", "AND Gate", "XOR Gate", "NAND Gate"], "AND Gate"),
    ("Digital Electronics and IoT Systems", "Number Systems & Boolean Logic", 2, "easy",
     "What is the 1's complement of the binary number 10101?",
     ["01010", "01011", "10110", "11010"], "01010"),
    ("Digital Electronics and IoT Systems", "Number Systems & Boolean Logic", 2, "easy",
     "According to Boolean algebra, what is the value of A + 1?",
     ["0", "1", "A", "A'"], "1"),
    ("Digital Electronics and IoT Systems", "Number Systems & Boolean Logic", 3, "easy",
     "Which pair of gates are known as universal gates?",
     ["AND and OR", "NAND and NOR", "XOR and XNOR", "NOT and AND"], "NAND and NOR"),

    # Combinational Logic Circuits (Easy & Medium)
    ("Digital Electronics and IoT Systems", "Combinational Logic Circuits", 2, "easy",
     "How many select lines are required for an 8-to-1 Multiplexer?",
     ["2", "3", "4", "8"], "3"),
    ("Digital Electronics and IoT Systems", "Combinational Logic Circuits", 5, "medium",
     "In a Half Adder circuit, which gate produces the Sum output and which produces the Carry output?",
     ["XOR for Sum, AND for Carry", "AND for Sum, XOR for Carry", "OR for Sum, AND for Carry", "NAND for Sum, NOR for Carry"],
     "XOR for Sum, AND for Carry"),
    ("Digital Electronics and IoT Systems", "Combinational Logic Circuits", 5, "medium",
     "A Full Adder can be constructed using how many Half Adders and OR gates?",
     ["1 Half Adder and 1 OR gate", "2 Half Adders and 1 OR gate", "2 Half Adders and 2 OR gates", "3 Half Adders and 1 AND gate"],
     "2 Half Adders and 1 OR gate"),
    ("Digital Electronics and IoT Systems", "Combinational Logic Circuits", 5, "medium",
     "What is the primary function of a 3-to-8 Line Decoder?",
     ["Converts 8 inputs to 3 outputs", "Activates one of 8 output lines based on a 3-bit binary input", "Multiplexes 8 signals into 1", "Stores 3 bits of data"],
     "Activates one of 8 output lines based on a 3-bit binary input"),

    # K-Map & Logic Optimization (Medium & Hard)
    ("Digital Electronics and IoT Systems", "K-Map & Logic Optimization", 5, "medium",
     "How many cells are present in a 4-variable Karnaugh Map (K-Map)?",
     ["8", "12", "16", "32"], "16"),
    ("Digital Electronics and IoT Systems", "K-Map & Logic Optimization", 5, "medium",
     "In a K-Map, grouping 4 adjacent 1s eliminates how many variables?",
     ["1 variable", "2 variables", "3 variables", "4 variables"], "2 variables"),
    ("Digital Electronics and IoT Systems", "K-Map & Logic Optimization", 10, "hard",
     "Simplify the Boolean function F(A, B, C, D) = Sigma m(0, 1, 2, 4, 5, 6, 8, 9, 12, 13, 14) using K-Map.",
     ["C' + D'A'", "A'D' + C'", "B'C' + D'", "C' + A'B'"], "C' + A'D'"),
    ("Digital Electronics and IoT Systems", "K-Map & Logic Optimization", 10, "hard",
     "Which simplified expression represents F(A, B, C) = (A + B)(A + C) using Boolean identities?",
     ["A + BC", "AB + C", "A(B + C)", "A + B + C"], "A + BC"),

    # IoT Systems & Architecture (Easy, Medium, Hard)
    ("Digital Electronics and IoT Systems", "IoT Systems & Sensors", 2, "easy",
     "Which protocol is lightweight and widely used for publish/subscribe messaging in IoT?",
     ["FTP", "MQTT", "SMTP", "POP3"], "MQTT"),
    ("Digital Electronics and IoT Systems", "IoT Systems & Sensors", 5, "medium",
     "Which component converts analog sensor signals into digital values for a microcontroller?",
     ["DAC", "ADC", "PWM", "UART"], "ADC"),
    ("Digital Electronics and IoT Systems", "IoT Systems & Sensors", 10, "hard",
     "In an IoT edge-computing architecture, what is the primary advantage of processing sensor data locally before cloud transmission?",
     ["Increases network bandwidth usage", "Reduces latency and bandwidth consumption", "Eliminates the need for sensors", "Disables encryption"],
     "Reduces latency and bandwidth consumption"),

    # Sequential Circuits (Hard)
    ("Digital Electronics and IoT Systems", "Sequential Logic Circuits", 10, "hard",
     "What is the race-around condition in a JK Flip-Flop, and how is it eliminated?",
     ["Occurs when J=K=0; fixed by SR latch", "Occurs when J=K=1 with wide clock pulse; fixed by Master-Slave JK or edge triggering", "Occurs when J=1, K=0; fixed by D flip-flop", "Occurs when clock is 0; fixed by T flip-flop"],
     "Occurs when J=K=1 with wide clock pulse; fixed by Master-Slave JK or edge triggering"),
]


def init_db(db_path: Path | None = None, seed: bool = True) -> None:
    """Create database tables and optionally seed demo users, questions, and a sample schedule."""
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)

        if not seed:
            return

        user_count = conn.execute("SELECT COUNT(*) FROM Users").fetchone()[0]
        if user_count == 0:
            demo_users = [
                ("Dr. Amit Kumar Das", "teacher", "teacher@niet.edu", hash_password("teacher123")),
                ("Ayan Vaish", "student", "ayan@niet.edu", hash_password("student123")),
                ("Ayush Lohia", "student", "ayush.l@niet.edu", hash_password("student123")),
            ]
            conn.executemany(
                "INSERT INTO Users (name, role, email, password) VALUES (?, ?, ?, ?)",
                demo_users,
            )

        q_count = conn.execute("SELECT COUNT(*) FROM Questions").fetchone()[0]
        if q_count == 0:
            conn.executemany(
                """
                INSERT INTO Questions (subject, topic, marks, difficulty, question_text, options_json, answer, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                [
                    (subj, topic, marks, diff, text, json.dumps(opts), ans)
                    for subj, topic, marks, diff, text, opts, ans in SEED_QUESTIONS
                ],
            )

        # Seed one live sample approved paper + schedule if none exist
        paper_count = conn.execute("SELECT COUNT(*) FROM Papers").fetchone()[0]
        if paper_count == 0:
            teacher = conn.execute(
                "SELECT user_id FROM Users WHERE role = 'teacher' LIMIT 1"
            ).fetchone()
            sample_qs = conn.execute(
                "SELECT question_id, marks FROM Questions WHERE is_active = 1 LIMIT 5"
            ).fetchall()
            if teacher and sample_qs:
                q_ids = [r["question_id"] for r in sample_qs]
                total_marks = sum(r["marks"] for r in sample_qs)
                now = datetime.now()
                today = now.strftime("%Y-%m-%d")
                start_t = (now - timedelta(minutes=15)).strftime("%H:%M")
                end_t = (now + timedelta(hours=2)).strftime("%H:%M")
                cur = conn.execute(
                    """
                    INSERT INTO Papers (user_id, title, subject, total_marks, difficulty_mix, question_ids_json, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'approved', ?)
                    """,
                    (
                        teacher["user_id"],
                        "DCE0101 Mid-Term Practice Quiz",
                        "Digital Electronics and IoT Systems",
                        total_marks,
                        json.dumps({"easy": 60, "medium": 40, "hard": 0}),
                        json.dumps(q_ids),
                        now.isoformat(timespec="seconds"),
                    ),
                )
                paper_id = cur.lastrowid
                conn.execute(
                    "INSERT INTO Schedules (paper_id, date, start_time, end_time) VALUES (?, ?, ?, ?)",
                    (paper_id, today, start_t, end_t),
                )
