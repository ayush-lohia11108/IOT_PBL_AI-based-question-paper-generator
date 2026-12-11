"""Module 1 (Boolean Logic) & Module 2 (Combinational Logic) core engine."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class EligibilityResult:
    """Boolean decision flags for a single question (Module 1 & 2)."""

    question_id: int
    is_active: bool
    matches_subject: bool
    matches_topic: bool
    matches_difficulty: bool
    not_duplicate: bool

    @property
    def eligible(self) -> bool:
        return (
            self.is_active
            and self.matches_subject
            and self.matches_topic
            and self.matches_difficulty
            and self.not_duplicate
        )


def evaluate_question_eligibility(
    question: dict[str, Any],
    subject: str | None = None,
    topics: list[str] | None = None,
    allowed_difficulties: set[str] | None = None,
    selected_ids: set[int] | None = None,
) -> EligibilityResult:
    """Evaluate Boolean eligibility conditions for a question."""
    qid = int(question["question_id"])
    is_active = bool(question.get("is_active", 1))
    matches_subject = (
        not subject
        or subject.lower() == "all"
        or question["subject"].strip().lower() == subject.strip().lower()
    )
    normalized_topics = {t.strip().lower() for t in (topics or []) if t.strip()}
    matches_topic = (
        not normalized_topics
        or question["topic"].strip().lower() in normalized_topics
    )
    matches_difficulty = (
        not allowed_difficulties
        or question["difficulty"].strip().lower() in allowed_difficulties
    )
    not_duplicate = selected_ids is None or qid not in selected_ids

    return EligibilityResult(
        question_id=qid,
        is_active=is_active,
        matches_subject=matches_subject,
        matches_topic=matches_topic,
        matches_difficulty=matches_difficulty,
        not_duplicate=not_duplicate,
    )


@dataclass
class GenerationResult:
    """Outcome of the paper generation algorithm."""

    success: bool
    selected_questions: list[dict[str, Any]] = field(default_factory=list)
    total_marks: int = 0
    difficulty_breakdown: dict[str, int] = field(default_factory=dict)
    message: str = ""


def _compute_difficulty_targets(
    total_marks: int, difficulty_mix: dict[str, int]
) -> dict[str, int]:
    """Convert percentage mix (e.g. {'easy': 40, 'medium': 40, 'hard': 20}) to mark targets."""
    mix_sum = sum(max(0, int(difficulty_mix.get(k, 0))) for k in ("easy", "medium", "hard"))
    if mix_sum <= 0:
        return {"easy": total_marks // 3, "medium": total_marks // 3, "hard": total_marks - 2 * (total_marks // 3)}

    targets = {}
    allocated = 0
    keys = ["easy", "medium", "hard"]
    for k in keys[:-1]:
        pct = max(0, int(difficulty_mix.get(k, 0)))
        val = round(total_marks * pct / mix_sum)
        targets[k] = val
        allocated += val
    targets[keys[-1]] = max(0, total_marks - allocated)
    return targets


def _solve_exact_marks(
    candidates: list[dict[str, Any]],
    total_marks: int,
    targets: dict[str, int],
    num_questions: int | None = None,
) -> list[dict[str, Any]] | None:
    """Find a duplicate-free subset of candidates summing to exact total_marks.

    Uses memoized branch-and-bound / backtracking prioritizing the requested
    difficulty-mark distribution.
    """
    n = len(candidates)
    if n == 0 or total_marks <= 0:
        return None

    # Suffix sum of marks for pruning
    suffix_marks = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        suffix_marks[i] = suffix_marks[i + 1] + int(candidates[i]["marks"])

    if suffix_marks[0] < total_marks:
        return None

    best_solution: list[dict[str, Any]] | None = None
    best_penalty = float("inf")
    visited_states: set[tuple[int, int, int]] = set()
    # Cap search iterations so large banks stay instantaneous
    steps = 0
    max_steps = 40_000

    def penalty_for(picked: list[dict[str, Any]]) -> float:
        actual = {"easy": 0, "medium": 0, "hard": 0}
        for q in picked:
            actual[q["difficulty"]] += int(q["marks"])
        return sum(abs(actual[d] - targets[d]) for d in actual)

    def backtrack(idx: int, current_marks: int, picked: list[dict[str, Any]]) -> None:
        nonlocal best_solution, best_penalty, steps
        steps += 1
        if steps > max_steps:
            return
        if best_penalty == 0 and best_solution is not None:
            return

        if current_marks == total_marks:
            if num_questions is not None and len(picked) != num_questions:
                return
            pen = penalty_for(picked)
            if pen < best_penalty:
                best_penalty = pen
                best_solution = list(picked)
            return

        if idx >= n or current_marks > total_marks:
            return
        if current_marks + suffix_marks[idx] < total_marks:
            return
        if num_questions is not None:
            remaining_slots = num_questions - len(picked)
            if remaining_slots <= 0 or (n - idx) < remaining_slots:
                return

        state_key = (idx, current_marks, len(picked))
        if state_key in visited_states and best_solution is not None:
            return
        visited_states.add(state_key)

        q = candidates[idx]
        q_marks = int(q["marks"])

        # Try including q first if it fits
        if current_marks + q_marks <= total_marks:
            picked.append(q)
            backtrack(idx + 1, current_marks + q_marks, picked)
            picked.pop()

        # Try skipping q
        backtrack(idx + 1, current_marks, picked)

    backtrack(0, 0, [])
    return best_solution


def generate_balanced_paper(
    questions: list[dict[str, Any]],
    total_marks: int,
    difficulty_mix: dict[str, int] | None = None,
    subject: str | None = None,
    topics: list[str] | None = None,
    num_questions: int | None = None,
    seed: int | None = None,
) -> GenerationResult:
    """Select non-duplicate eligible questions matching exact total_marks and difficulty mix.

    Implements Report Flowchart 4 & Validation Plan Test Cases 1 & 2:
    - Rejects duplicates (by question_id).
    - Reports failure if question bank cannot satisfy total_marks or constraints.
    """
    if total_marks <= 0:
        return GenerationResult(success=False, message="Total marks must be greater than 0.")

    mix = difficulty_mix or {"easy": 40, "medium": 40, "hard": 20}
    allowed_difficulties = {
        d for d in ("easy", "medium", "hard") if int(mix.get(d, 0)) > 0
    }
    if not allowed_difficulties:
        allowed_difficulties = {"easy", "medium", "hard"}

    # Deduplicate input bank and apply Module 1 & 2 Boolean eligibility filter
    seen_ids: set[int] = set()
    eligible_pool: list[dict[str, Any]] = []
    for q in questions:
        elig = evaluate_question_eligibility(
            q,
            subject=subject,
            topics=topics,
            allowed_difficulties=allowed_difficulties,
            selected_ids=seen_ids,
        )
        if elig.eligible:
            seen_ids.add(elig.question_id)
            eligible_pool.append(q)

    available_marks = sum(int(q["marks"]) for q in eligible_pool)
    if available_marks < total_marks:
        return GenerationResult(
            success=False,
            message=(
                f"Question bank lacks enough marks: requested {total_marks} marks, "
                f"but only {available_marks} eligible marks are available."
            ),
        )

    if num_questions is not None and len(eligible_pool) < num_questions:
        return GenerationResult(
            success=False,
            message=(
                f"Question bank lacks enough questions: requested {num_questions}, "
                f"but only {len(eligible_pool)} eligible questions are available."
            ),
        )

    rng = random.Random(seed)
    shuffled = list(eligible_pool)
    rng.shuffle(shuffled)

    targets = _compute_difficulty_targets(total_marks, mix)
    # Order candidates to prioritize difficulties with higher remaining target
    shuffled.sort(key=lambda q: (-targets.get(q["difficulty"], 0), -int(q["marks"])))

    selected = _solve_exact_marks(shuffled, total_marks, targets, num_questions=num_questions)

    if selected is None:
        return GenerationResult(
            success=False,
            message=(
                f"Cannot assemble an exact {total_marks}-mark paper"
                + (f" with {num_questions} questions" if num_questions else "")
                + " from the available question mark values and difficulty mix."
            ),
        )

    # Final duplicate guard
    final_ids = [int(q["question_id"]) for q in selected]
    if len(final_ids) != len(set(final_ids)):
        return GenerationResult(
            success=False,
            message="Duplicate question detected and rejected.",
        )

    breakdown = {"easy": 0, "medium": 0, "hard": 0}
    for q in selected:
        breakdown[q["difficulty"]] += int(q["marks"])

    return GenerationResult(
        success=True,
        selected_questions=selected,
        total_marks=sum(int(q["marks"]) for q in selected),
        difficulty_breakdown=breakdown,
        message="Draft paper generated successfully.",
    )


def validate_no_duplicates(question_ids: list[int]) -> bool:
    """Return True if all question_ids are unique (Module 2 duplicate check)."""
    return len(question_ids) == len(set(question_ids))


@dataclass
class AccessDecision:
    """Module 2 Combinational Logic decision for scheduled test access."""

    allowed: bool
    status: str  # 'open', 'upcoming', 'closed', 'not_scheduled', 'unauthorized'
    message: str
    conditions: dict[str, bool]


def check_test_access(
    user_role: str,
    paper_status: str,
    schedule: dict[str, Any] | None,
    current_time: datetime | None = None,
) -> AccessDecision:
    """Evaluate combinational access-control logic for a scheduled test.

    Report Flowchart 2 & 5 + Validation Plan Test Cases 3, 4, 5:
    - Before start time -> denied ("Test will be available at scheduled time")
    - During [start_time, end_time] for authorized student -> allowed
    - After end time -> denied
    """
    now = current_time or datetime.now()
    is_authorized_student = user_role == "student"
    is_approved = paper_status == "approved"
    has_schedule = schedule is not None

    if not is_authorized_student:
        return AccessDecision(
            allowed=False,
            status="unauthorized",
            message="Only authorized students can attempt tests.",
            conditions={
                "is_authorized_student": False,
                "is_approved": is_approved,
                "has_schedule": has_schedule,
                "after_start": False,
                "before_end": False,
            },
        )

    if not is_approved or not has_schedule:
        return AccessDecision(
            allowed=False,
            status="not_scheduled",
            message="Test is not currently scheduled or approved.",
            conditions={
                "is_authorized_student": True,
                "is_approved": is_approved,
                "has_schedule": has_schedule,
                "after_start": False,
                "before_end": False,
            },
        )

    date_str = schedule["date"]
    start_dt = datetime.strptime(f"{date_str} {schedule['start_time']}", "%Y-%m-%d %H:%M")
    end_dt = datetime.strptime(f"{date_str} {schedule['end_time']}", "%Y-%m-%d %H:%M")

    after_start = now >= start_dt
    before_end = now <= end_dt
    conditions = {
        "is_authorized_student": is_authorized_student,
        "is_approved": is_approved,
        "has_schedule": has_schedule,
        "after_start": after_start,
        "before_end": before_end,
    }

    if not after_start:
        return AccessDecision(
            allowed=False,
            status="upcoming",
            message="Test will be available at scheduled time",
            conditions=conditions,
        )

    if not before_end:
        return AccessDecision(
            allowed=False,
            status="closed",
            message="Test window has closed. Access denied.",
            conditions=conditions,
        )

    return AccessDecision(
        allowed=True,
        status="open",
        message="Access granted.",
        conditions=conditions,
    )
