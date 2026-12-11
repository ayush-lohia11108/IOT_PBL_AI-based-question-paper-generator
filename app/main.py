"""FastAPI application for the AI-Based Question Paper Generator."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.ai_generator import generate_ai_questions
from app.database import get_connection, hash_password, init_db, verify_password
from app.logic import (
    check_test_access,
    evaluate_question_eligibility,
    generate_balanced_paper,
    validate_no_duplicates,
)
from app.pdf_export import build_paper_pdf

APP_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(APP_DIR / "templates"))
SESSION_SECRET = os.environ.get("QPG_SESSION_SECRET", "niet-dce0101-b11-secret-key")
SESSION_COOKIE = "qpg_session"


def _sign_token(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_token(token: str) -> dict[str, Any] | None:
    if "." not in token:
        return None
    b64, sig = token.rsplit(".", 1)
    expected = hmac.new(SESSION_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        raw = base64.urlsafe_b64decode(b64.encode("ascii"))
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(seed=True)
    yield


app = FastAPI(
    title="AI-Based Question Paper Generator",
    description="NIET DCE0101 (Team B11) — Digital Electronics & IoT Systems Question Paper Generator",
    version="1.0.0",
    lifespan=lifespan,
)


def _row_to_question(row: Any) -> dict[str, Any]:
    return {
        "question_id": row["question_id"],
        "subject": row["subject"],
        "topic": row["topic"],
        "marks": row["marks"],
        "difficulty": row["difficulty"],
        "question_text": row["question_text"],
        "options": json.loads(row["options_json"] or "[]"),
        "answer": row["answer"],
        "is_active": bool(row["is_active"]),
    }


def get_current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    payload = _verify_token(token)
    if not payload or "user_id" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid session")
    with get_connection() as conn:
        user = conn.execute(
            "SELECT user_id, name, role, email FROM Users WHERE user_id = ?",
            (payload["user_id"],),
        ).fetchone()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return dict(user)


def require_teacher(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "teacher":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Teacher access required")
    return user


def require_student(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "student":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
    return user


# --- Pydantic Schemas ---


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=3, max_length=120)
    password: str = Field(min_length=4, max_length=120)
    role: str = Field(pattern="^(teacher|student)$")


class LoginRequest(BaseModel):
    email: str
    password: str


class QuestionCreate(BaseModel):
    subject: str = Field(min_length=1)
    topic: str = Field(min_length=1)
    marks: int = Field(gt=0, le=100)
    difficulty: str = Field(pattern="^(easy|medium|hard)$")
    question_text: str = Field(min_length=3)
    options: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1)
    is_active: bool = True


class QuestionUpdate(BaseModel):
    subject: str | None = None
    topic: str | None = None
    marks: int | None = Field(default=None, gt=0, le=100)
    difficulty: str | None = Field(default=None, pattern="^(easy|medium|hard)$")
    question_text: str | None = None
    options: list[str] | None = None
    answer: str | None = None
    is_active: bool | None = None


class AIGenerateQuestionsRequest(BaseModel):
    subject: str = "Digital Electronics and IoT Systems"
    topic: str = "Number Systems & Boolean Logic"
    difficulty: str = Field(default="medium", pattern="^(easy|medium|hard)$")
    marks: int = Field(default=5, gt=0, le=50)
    count: int = Field(default=2, ge=1, le=5)
    save_to_bank: bool = True


class PaperGenerateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    subject: str = "Digital Electronics and IoT Systems"
    topics: list[str] = Field(default_factory=list)
    total_marks: int = Field(gt=0, le=500)
    difficulty_mix: dict[str, int] = Field(
        default_factory=lambda: {"easy": 40, "medium": 40, "hard": 20}
    )
    num_questions: int | None = Field(default=None, gt=0, le=100)


class PaperUpdateRequest(BaseModel):
    title: str | None = None
    question_ids: list[int] | None = None
    status: str | None = Field(default=None, pattern="^(draft|approved)$")


class ScheduleRequest(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    end_time: str = Field(pattern=r"^\d{2}:\d{2}$")


class SubmitTestRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class InspectEligibilityRequest(BaseModel):
    subject: str | None = None
    topics: list[str] = Field(default_factory=list)
    allowed_difficulties: list[str] = Field(default_factory=lambda: ["easy", "medium", "hard"])
    selected_ids: list[int] = Field(default_factory=list)


# --- Page & Health ---


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return TEMPLATES.TemplateResponse(request, "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "ai-question-paper-generator"}


# --- Auth Routes ---


@app.post("/api/auth/register")
def register(body: RegisterRequest, response: Response):
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT user_id FROM Users WHERE lower(email) = lower(?)", (body.email,)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=400, detail="Email already registered")
        cur = conn.execute(
            "INSERT INTO Users (name, role, email, password) VALUES (?, ?, ?, ?)",
            (body.name.strip(), body.role, body.email.strip().lower(), hash_password(body.password)),
        )
        user_id = cur.lastrowid
    user = {"user_id": user_id, "name": body.name.strip(), "role": body.role, "email": body.email.strip().lower()}
    token = _sign_token({"user_id": user_id, "role": body.role})
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"user": user, "token": token}


@app.post("/api/auth/login")
def login(body: LoginRequest, response: Response):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT user_id, name, role, email, password FROM Users WHERE lower(email) = lower(?)",
            (body.email.strip(),),
        ).fetchone()
    if not row or not verify_password(body.password, row["password"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    user = {"user_id": row["user_id"], "name": row["name"], "role": row["role"], "email": row["email"]}
    token = _sign_token({"user_id": row["user_id"], "role": row["role"]})
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"user": user, "token": token}


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"message": "Logged out"}


@app.get("/api/auth/me")
def me(user: dict[str, Any] = Depends(get_current_user)):
    return {"user": user}


# --- Question Bank Routes (Teacher) ---


@app.get("/api/questions")
def list_questions(
    subject: str | None = None,
    topic: str | None = None,
    difficulty: str | None = None,
    active_only: bool = False,
    user: dict[str, Any] = Depends(require_teacher),
):
    query = "SELECT * FROM Questions WHERE 1=1"
    params: list[Any] = []
    if subject and subject.lower() != "all":
        query += " AND lower(subject) = lower(?)"
        params.append(subject)
    if topic and topic.lower() != "all":
        query += " AND lower(topic) = lower(?)"
        params.append(topic)
    if difficulty and difficulty.lower() != "all":
        query += " AND lower(difficulty) = lower(?)"
        params.append(difficulty)
    if active_only:
        query += " AND is_active = 1"
    query += " ORDER BY question_id DESC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return {"questions": [_row_to_question(r) for r in rows]}


@app.post("/api/questions", status_code=201)
def create_question(body: QuestionCreate, user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO Questions (subject, topic, marks, difficulty, question_text, options_json, answer, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.subject.strip(),
                body.topic.strip(),
                body.marks,
                body.difficulty,
                body.question_text.strip(),
                json.dumps([o.strip() for o in body.options if o.strip()]),
                body.answer.strip(),
                1 if body.is_active else 0,
            ),
        )
        row = conn.execute("SELECT * FROM Questions WHERE question_id = ?", (cur.lastrowid,)).fetchone()
    return {"question": _row_to_question(row)}


@app.put("/api/questions/{question_id}")
def update_question(
    question_id: int, body: QuestionUpdate, user: dict[str, Any] = Depends(require_teacher)
):
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT * FROM Questions WHERE question_id = ?", (question_id,)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Question not found")
        updates = {
            "subject": body.subject.strip() if body.subject is not None else existing["subject"],
            "topic": body.topic.strip() if body.topic is not None else existing["topic"],
            "marks": body.marks if body.marks is not None else existing["marks"],
            "difficulty": body.difficulty if body.difficulty is not None else existing["difficulty"],
            "question_text": (
                body.question_text.strip() if body.question_text is not None else existing["question_text"]
            ),
            "options_json": (
                json.dumps([o.strip() for o in body.options if o.strip()])
                if body.options is not None
                else existing["options_json"]
            ),
            "answer": body.answer.strip() if body.answer is not None else existing["answer"],
            "is_active": (
                (1 if body.is_active else 0) if body.is_active is not None else existing["is_active"]
            ),
        }
        conn.execute(
            """
            UPDATE Questions
            SET subject = ?, topic = ?, marks = ?, difficulty = ?, question_text = ?,
                options_json = ?, answer = ?, is_active = ?
            WHERE question_id = ?
            """,
            (
                updates["subject"],
                updates["topic"],
                updates["marks"],
                updates["difficulty"],
                updates["question_text"],
                updates["options_json"],
                updates["answer"],
                updates["is_active"],
                question_id,
            ),
        )
        row = conn.execute("SELECT * FROM Questions WHERE question_id = ?", (question_id,)).fetchone()
    return {"question": _row_to_question(row)}


@app.delete("/api/questions/{question_id}")
def delete_question(question_id: int, user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM Questions WHERE question_id = ?", (question_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Question not found")
    return {"deleted": question_id}


@app.post("/api/questions/ai-generate")
def ai_generate_questions(
    body: AIGenerateQuestionsRequest, user: dict[str, Any] = Depends(require_teacher)
):
    generated, source = generate_ai_questions(
        subject=body.subject.strip(),
        topic=body.topic.strip(),
        difficulty=body.difficulty,
        marks=body.marks,
        count=body.count,
    )
    saved = []
    if body.save_to_bank:
        with get_connection() as conn:
            for item in generated:
                cur = conn.execute(
                    """
                    INSERT INTO Questions (subject, topic, marks, difficulty, question_text, options_json, answer, is_active)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        item["subject"],
                        item["topic"],
                        item["marks"],
                        item["difficulty"],
                        item["question_text"],
                        json.dumps(item["options"]),
                        item["answer"],
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM Questions WHERE question_id = ?", (cur.lastrowid,)
                ).fetchone()
                saved.append(_row_to_question(row))
    return {"source": source, "questions": saved if body.save_to_bank else generated}


# --- Paper Generation & Scheduling (Teacher) ---


def _hydrate_paper(conn: Any, paper_row: Any) -> dict[str, Any]:
    q_ids = json.loads(paper_row["question_ids_json"] or "[]")
    questions: list[dict[str, Any]] = []
    if q_ids:
        placeholders = ",".join("?" for _ in q_ids)
        rows = conn.execute(
            f"SELECT * FROM Questions WHERE question_id IN ({placeholders})", q_ids
        ).fetchall()
        by_id = {r["question_id"]: _row_to_question(r) for r in rows}
        questions = [by_id[qid] for qid in q_ids if qid in by_id]

    schedule_row = conn.execute(
        "SELECT * FROM Schedules WHERE paper_id = ? ORDER BY schedule_id DESC LIMIT 1",
        (paper_row["paper_id"],),
    ).fetchone()
    schedule = dict(schedule_row) if schedule_row else None

    return {
        "paper_id": paper_row["paper_id"],
        "user_id": paper_row["user_id"],
        "title": paper_row["title"],
        "subject": paper_row["subject"],
        "total_marks": paper_row["total_marks"],
        "difficulty_mix": json.loads(paper_row["difficulty_mix"] or "{}"),
        "question_ids": q_ids,
        "questions": questions,
        "status": paper_row["status"],
        "created_at": paper_row["created_at"],
        "schedule": schedule,
    }


@app.post("/api/papers/generate", status_code=201)
def generate_paper(body: PaperGenerateRequest, user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM Questions").fetchall()
        bank = [_row_to_question(r) for r in rows]

    result = generate_balanced_paper(
        questions=bank,
        total_marks=body.total_marks,
        difficulty_mix=body.difficulty_mix,
        subject=body.subject,
        topics=body.topics,
        num_questions=body.num_questions,
    )
    if not result.success:
        raise HTTPException(status_code=400, detail=result.message)

    q_ids = [q["question_id"] for q in result.selected_questions]
    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO Papers (user_id, title, subject, total_marks, difficulty_mix, question_ids_json, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)
            """,
            (
                user["user_id"],
                body.title.strip(),
                body.subject.strip(),
                result.total_marks,
                json.dumps(body.difficulty_mix),
                json.dumps(q_ids),
                now_iso,
            ),
        )
        paper_row = conn.execute(
            "SELECT * FROM Papers WHERE paper_id = ?", (cur.lastrowid,)
        ).fetchone()
        paper = _hydrate_paper(conn, paper_row)

    return {
        "message": result.message,
        "difficulty_breakdown": result.difficulty_breakdown,
        "paper": paper,
    }


@app.get("/api/papers")
def list_papers(user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM Papers ORDER BY paper_id DESC").fetchall()
        papers = [_hydrate_paper(conn, r) for r in rows]
    return {"papers": papers}


@app.get("/api/papers/{paper_id}")
def get_paper(paper_id: int, user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        paper = _hydrate_paper(conn, row)
    return {"paper": paper}


@app.put("/api/papers/{paper_id}")
def update_paper(
    paper_id: int, body: PaperUpdateRequest, user: dict[str, Any] = Depends(require_teacher)
):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")

        new_title = body.title.strip() if body.title is not None else row["title"]
        new_status = body.status if body.status is not None else row["status"]
        new_q_ids_json = row["question_ids_json"]
        new_total_marks = row["total_marks"]

        if body.question_ids is not None:
            if not body.question_ids:
                raise HTTPException(status_code=400, detail="Paper must contain at least one question.")
            if not validate_no_duplicates(body.question_ids):
                raise HTTPException(status_code=400, detail="Duplicate questions are not allowed in a paper.")
            placeholders = ",".join("?" for _ in body.question_ids)
            q_rows = conn.execute(
                f"SELECT question_id, marks FROM Questions WHERE question_id IN ({placeholders})",
                body.question_ids,
            ).fetchall()
            if len(q_rows) != len(body.question_ids):
                raise HTTPException(status_code=400, detail="One or more question IDs do not exist.")
            new_total_marks = sum(r["marks"] for r in q_rows)
            new_q_ids_json = json.dumps(body.question_ids)

        conn.execute(
            """
            UPDATE Papers SET title = ?, question_ids_json = ?, total_marks = ?, status = ?
            WHERE paper_id = ?
            """,
            (new_title, new_q_ids_json, new_total_marks, new_status, paper_id),
        )
        updated = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        paper = _hydrate_paper(conn, updated)
    return {"paper": paper}


@app.post("/api/papers/{paper_id}/approve")
def approve_paper(paper_id: int, user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        conn.execute("UPDATE Papers SET status = 'approved' WHERE paper_id = ?", (paper_id,))
        updated = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        paper = _hydrate_paper(conn, updated)
    return {"message": "Paper approved", "paper": paper}


@app.post("/api/papers/{paper_id}/schedule")
def schedule_paper(
    paper_id: int, body: ScheduleRequest, user: dict[str, Any] = Depends(require_teacher)
):
    start_dt = datetime.strptime(f"{body.date} {body.start_time}", "%Y-%m-%d %H:%M")
    end_dt = datetime.strptime(f"{body.date} {body.end_time}", "%Y-%m-%d %H:%M")
    if end_dt <= start_dt:
        raise HTTPException(status_code=400, detail="End time must be after start time.")

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")

        conn.execute("UPDATE Papers SET status = 'approved' WHERE paper_id = ?", (paper_id,))
        conn.execute("DELETE FROM Schedules WHERE paper_id = ?", (paper_id,))
        conn.execute(
            "INSERT INTO Schedules (paper_id, date, start_time, end_time) VALUES (?, ?, ?, ?)",
            (paper_id, body.date, body.start_time, body.end_time),
        )
        updated = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        paper = _hydrate_paper(conn, updated)
    return {"message": "Test scheduled and published", "paper": paper}


@app.get("/api/papers/{paper_id}/pdf")
def export_paper_pdf(paper_id: int, user: dict[str, Any] = Depends(require_teacher)):
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Paper not found")
        paper = _hydrate_paper(conn, row)

    pdf_bytes = build_paper_pdf(paper, paper["questions"], paper["schedule"])
    filename = f"paper_{paper_id}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Student Scheduled Test & Submission Routes ---


@app.get("/api/student/tests")
def list_student_tests(user: dict[str, Any] = Depends(require_student)):
    now = datetime.now()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM Papers WHERE status = 'approved' ORDER BY paper_id DESC"
        ).fetchall()
        results_rows = conn.execute(
            "SELECT * FROM Results WHERE user_id = ?", (user["user_id"],)
        ).fetchall()
        submitted_map = {r["paper_id"]: dict(r) for r in results_rows}

        tests = []
        for r in rows:
            schedule_row = conn.execute(
                "SELECT * FROM Schedules WHERE paper_id = ? ORDER BY schedule_id DESC LIMIT 1",
                (r["paper_id"],),
            ).fetchone()
            schedule = dict(schedule_row) if schedule_row else None
            decision = check_test_access(user["role"], r["status"], schedule, current_time=now)
            submission = submitted_map.get(r["paper_id"])
            tests.append(
                {
                    "paper_id": r["paper_id"],
                    "title": r["title"],
                    "subject": r["subject"],
                    "total_marks": r["total_marks"],
                    "schedule": schedule,
                    "access": {
                        "allowed": decision.allowed and submission is None,
                        "status": "submitted" if submission else decision.status,
                        "message": (
                            f"Submitted (Score: {submission['score']}/{submission['max_marks']})"
                            if submission
                            else decision.message
                        ),
                        "conditions": decision.conditions,
                    },
                    "submission": submission,
                }
            )
    return {"tests": tests}


@app.get("/api/student/tests/{paper_id}")
def get_student_test(paper_id: int, user: dict[str, Any] = Depends(require_student)):
    now = datetime.now()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Test not found")
        schedule_row = conn.execute(
            "SELECT * FROM Schedules WHERE paper_id = ? ORDER BY schedule_id DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        schedule = dict(schedule_row) if schedule_row else None

        decision = check_test_access(user["role"], row["status"], schedule, current_time=now)
        if not decision.allowed:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": decision.message,
                    "status": decision.status,
                    "conditions": decision.conditions,
                },
            )

        existing = conn.execute(
            "SELECT * FROM Results WHERE user_id = ? AND paper_id = ?",
            (user["user_id"], paper_id),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="You have already submitted this test.")

        paper = _hydrate_paper(conn, row)

    # Strip answers before sending paper to student
    sanitized_questions = [
        {
            "question_id": q["question_id"],
            "subject": q["subject"],
            "topic": q["topic"],
            "marks": q["marks"],
            "difficulty": q["difficulty"],
            "question_text": q["question_text"],
            "options": q["options"],
        }
        for q in paper["questions"]
    ]
    return {
        "paper": {
            "paper_id": paper["paper_id"],
            "title": paper["title"],
            "subject": paper["subject"],
            "total_marks": paper["total_marks"],
            "schedule": paper["schedule"],
            "questions": sanitized_questions,
        }
    }


@app.post("/api/student/tests/{paper_id}/submit")
def submit_student_test(
    paper_id: int, body: SubmitTestRequest, user: dict[str, Any] = Depends(require_student)
):
    now = datetime.now()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Test not found")
        schedule_row = conn.execute(
            "SELECT * FROM Schedules WHERE paper_id = ? ORDER BY schedule_id DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        schedule = dict(schedule_row) if schedule_row else None

        decision = check_test_access(user["role"], row["status"], schedule, current_time=now)
        if not decision.allowed:
            raise HTTPException(status_code=403, detail=decision.message)

        existing = conn.execute(
            "SELECT result_id FROM Results WHERE user_id = ? AND paper_id = ?",
            (user["user_id"], paper_id),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Test already submitted.")

        paper = _hydrate_paper(conn, row)
        score = 0
        for q in paper["questions"]:
            submitted_ans = body.answers.get(str(q["question_id"]), "").strip()
            if submitted_ans and submitted_ans.lower() == q["answer"].strip().lower():
                score += int(q["marks"])

        submitted_at = now.isoformat(timespec="seconds")
        cur = conn.execute(
            """
            INSERT INTO Results (user_id, paper_id, answers_json, score, max_marks, submitted_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user["user_id"],
                paper_id,
                json.dumps(body.answers),
                score,
                paper["total_marks"],
                submitted_at,
            ),
        )
        result_id = cur.lastrowid

    return {
        "message": "Test submitted successfully",
        "result": {
            "result_id": result_id,
            "paper_id": paper_id,
            "score": score,
            "max_marks": paper["total_marks"],
            "submitted_at": submitted_at,
        },
    }


@app.get("/api/results")
def list_results(user: dict[str, Any] = Depends(get_current_user)):
    with get_connection() as conn:
        if user["role"] == "teacher":
            rows = conn.execute(
                """
                SELECT r.*, u.name AS student_name, u.email AS student_email, p.title AS paper_title
                FROM Results r
                JOIN Users u ON r.user_id = u.user_id
                JOIN Papers p ON r.paper_id = p.paper_id
                ORDER BY r.result_id DESC
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT r.*, u.name AS student_name, u.email AS student_email, p.title AS paper_title
                FROM Results r
                JOIN Users u ON r.user_id = u.user_id
                JOIN Papers p ON r.paper_id = p.paper_id
                WHERE r.user_id = ?
                ORDER BY r.result_id DESC
                """,
                (user["user_id"],),
            ).fetchall()
    return {"results": [dict(r) for r in rows]}


# --- Module 1 & 2 Logic Inspector ---


@app.post("/api/logic/inspect-eligibility")
def inspect_eligibility(
    body: InspectEligibilityRequest, user: dict[str, Any] = Depends(require_teacher)
):
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM Questions ORDER BY question_id ASC").fetchall()
        questions = [_row_to_question(r) for r in rows]

    selected_set = set(body.selected_ids)
    allowed_diff = {d.lower() for d in body.allowed_difficulties}
    evaluations = []
    for q in questions:
        ev = evaluate_question_eligibility(
            q,
            subject=body.subject,
            topics=body.topics,
            allowed_difficulties=allowed_diff,
            selected_ids=selected_set,
        )
        evaluations.append(
            {
                "question_id": q["question_id"],
                "topic": q["topic"],
                "difficulty": q["difficulty"],
                "marks": q["marks"],
                "is_active": ev.is_active,
                "matches_subject": ev.matches_subject,
                "matches_topic": ev.matches_topic,
                "matches_difficulty": ev.matches_difficulty,
                "not_duplicate": ev.not_duplicate,
                "eligible": ev.eligible,
            }
        )
    return {"evaluations": evaluations}
