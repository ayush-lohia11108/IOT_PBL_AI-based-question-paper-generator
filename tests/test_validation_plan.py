"""Validation Plan & End-to-End Tests (Report Section 8)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import init_db
from app.logic import check_test_access, generate_balanced_paper, validate_no_duplicates
from app.main import app


@pytest.fixture()
def client(tmp_path: Path):
    db_file = tmp_path / "test_qpg.db"
    os.environ["QPG_DB_PATH"] = str(db_file)
    init_db(db_file, seed=True)
    with TestClient(app) as c:
        yield c
    os.environ.pop("QPG_DB_PATH", None)


def _login(client: TestClient, email: str, password: str) -> None:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text


# --- Report Section 8: Initial Validation Plan Test Cases ---


def test_case_1_insufficient_marks_reports_error_and_no_paper_published(client: TestClient):
    """Test Case 1: Question bank lacks enough marks -> reports error, no incomplete paper saved."""
    _login(client, "teacher@niet.edu", "teacher123")
    before = client.get("/api/papers").json()["papers"]

    res = client.post(
        "/api/papers/generate",
        json={
            "title": "Impossible 500-Mark Paper",
            "subject": "Digital Electronics and IoT Systems",
            "total_marks": 500,
            "difficulty_mix": {"easy": 40, "medium": 40, "hard": 20},
        },
    )
    assert res.status_code == 400
    assert "lacks enough marks" in res.json()["detail"].lower()

    after = client.get("/api/papers").json()["papers"]
    assert len(after) == len(before)


def test_case_2_duplicate_question_rejected():
    """Test Case 2: Same question considered twice -> duplicate is rejected."""
    dup_bank = [
        {"question_id": 1, "subject": "DE", "topic": "Logic", "marks": 5, "difficulty": "easy", "is_active": 1},
        {"question_id": 1, "subject": "DE", "topic": "Logic", "marks": 5, "difficulty": "easy", "is_active": 1},
        {"question_id": 2, "subject": "DE", "topic": "Logic", "marks": 5, "difficulty": "medium", "is_active": 1},
    ]
    res = generate_balanced_paper(dup_bank, total_marks=10, subject="DE")
    assert res.success is True
    ids = [q["question_id"] for q in res.selected_questions]
    assert len(ids) == len(set(ids)) == 2

    # Attempting to reach 15 marks by reusing question_id=1 must fail
    res_fail = generate_balanced_paper(dup_bank, total_marks=15, subject="DE")
    assert res_fail.success is False
    assert validate_no_duplicates([1, 1]) is False


def test_case_2b_api_rejects_duplicate_question_ids_on_paper_edit(client: TestClient):
    """Editing a paper with duplicate question IDs is rejected with 400."""
    _login(client, "teacher@niet.edu", "teacher123")
    papers = client.get("/api/papers").json()["papers"]
    paper_id = papers[0]["paper_id"]
    q_id = papers[0]["question_ids"][0]

    res = client.put(f"/api/papers/{paper_id}", json={"question_ids": [q_id, q_id]})
    assert res.status_code == 400
    assert "duplicate" in res.json()["detail"].lower()


def test_case_3_student_before_scheduled_start_denied(client: TestClient):
    """Test Case 3: Student tries before scheduled start -> access denied."""
    _login(client, "teacher@niet.edu", "teacher123")
    gen = client.post(
        "/api/papers/generate",
        json={
            "title": "Future Test",
            "subject": "Digital Electronics and IoT Systems",
            "total_marks": 10,
            "difficulty_mix": {"easy": 50, "medium": 50, "hard": 0},
        },
    )
    assert gen.status_code == 201, gen.text
    paper_id = gen.json()["paper"]["paper_id"]

    future = datetime.now() + timedelta(hours=2)
    end_future = future + timedelta(hours=1)
    # Handle day rollover cleanly by scheduling tomorrow if needed
    if end_future.date() != future.date():
        future = datetime.now().replace(hour=10, minute=0) + timedelta(days=1)
        end_future = future + timedelta(hours=1)

    sched = client.post(
        f"/api/papers/{paper_id}/schedule",
        json={
            "date": future.strftime("%Y-%m-%d"),
            "start_time": future.strftime("%H:%M"),
            "end_time": end_future.strftime("%H:%M"),
        },
    )
    assert sched.status_code == 200, sched.text

    _login(client, "ayan@niet.edu", "student123")
    attempt = client.get(f"/api/student/tests/{paper_id}")
    assert attempt.status_code == 403
    assert attempt.json()["detail"] == "Test will be available at scheduled time"


def test_case_4_authorized_student_during_window_opens_and_submits(client: TestClient):
    """Test Case 4: Authorized student enters during time window -> assessment opens and grades."""
    _login(client, "ayan@niet.edu", "student123")
    tests = client.get("/api/student/tests").json()["tests"]
    open_test = next(t for t in tests if t["access"]["status"] == "open")
    paper_id = open_test["paper_id"]

    res = client.get(f"/api/student/tests/{paper_id}")
    assert res.status_code == 200
    questions = res.json()["paper"]["questions"]
    assert len(questions) > 0
    # Answers must not be leaked to students
    assert "answer" not in questions[0]

    # Submit first option for each question
    answers = {str(q["question_id"]): q["options"][0] for q in questions}
    sub = client.post(f"/api/student/tests/{paper_id}/submit", json={"answers": answers})
    assert sub.status_code == 200
    assert "score" in sub.json()["result"]


def test_case_5_student_after_closing_time_denied():
    """Test Case 5: Student enters after closing time -> access denied."""
    past_date = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    decision = check_test_access(
        user_role="student",
        paper_status="approved",
        schedule={"date": past_date, "start_time": "09:00", "end_time": "10:00"},
    )
    assert decision.allowed is False
    assert decision.status == "closed"


def test_teacher_workflow_ai_generate_and_pdf_export(client: TestClient):
    """Verify AI-assisted question generation and PDF export."""
    _login(client, "teacher@niet.edu", "teacher123")
    ai_res = client.post(
        "/api/questions/ai-generate",
        json={
            "subject": "Digital Electronics and IoT Systems",
            "topic": "K-Map & Logic Optimization",
            "difficulty": "medium",
            "marks": 5,
            "count": 2,
            "save_to_bank": True,
        },
    )
    assert ai_res.status_code == 200
    assert len(ai_res.json()["questions"]) == 2

    papers = client.get("/api/papers").json()["papers"]
    pdf_res = client.get(f"/api/papers/{papers[0]['paper_id']}/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content[:4] == b"%PDF"
