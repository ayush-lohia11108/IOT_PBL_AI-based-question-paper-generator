# AI-Based Question Paper Generator

**NIET, Greater Noida** • Course: *Digital Electronics and IoT Systems (DCE0101)* • Team **B11**  
Aligned with **SDG 4 (Quality Education)** and **SDG 9 (Industry, Innovation and Infrastructure)**.

## Features Implemented (from Progress Report – 1)
- **Database Schema (SQLite)**: `Users`, `Questions`, `Papers`, `Schedules`, `Results`.
- **Module 1 (Number System & Boolean Logic)**: Structured question metadata, Boolean eligibility rules, running marks total, and exact-mark balanced paper generation (`app/logic.py`).
- **Module 2 (Combinational Logic Circuits)**: Duplicate rejection, active-question gating, and combinational time-window access control (`check_test_access`) + live **M1/M2 Logic Inspector** truth table.
- **AI-Assisted Question Generation**: Uses `google-genai` when `GEMINI_API_KEY` is set, with a built-in DCE0101 curated fallback (`app/ai_generator.py`).
- **PDF Export**: Downloadable formatted question papers via `fpdf2` (`app/pdf_export.py`).
- **Teacher & Student Web UI**: Role-based login, question bank management, draft generation, review/approval, scheduling, and timed student testing.

## Quick Start
```powershell
python -m uvicorn app.main:app --reload --port 8000
```
Open `http://127.0.0.1:8000` in your browser.

### Demo Accounts
- **Teacher**: `teacher@niet.edu` / `teacher123`
- **Student**: `ayan@niet.edu` / `student123`

## Running Tests
```powershell
python -m pytest -v
```
