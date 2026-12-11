"""AI-assisted question generator using google-genai with an offline fallback."""

from __future__ import annotations

import json
import os
import random
from typing import Any


FALLBACK_BANK: list[dict[str, Any]] = [
    {
        "topic": "Number Systems & Boolean Logic",
        "marks": 2,
        "difficulty": "easy",
        "question_text": "Convert the hexadecimal number (2F)16 to decimal.",
        "options": ["45", "47", "49", "51"],
        "answer": "47",
    },
    {
        "topic": "Number Systems & Boolean Logic",
        "marks": 2,
        "difficulty": "easy",
        "question_text": "What is the 2's complement of the 4-bit binary number 0110?",
        "options": ["1001", "1010", "1100", "0111"],
        "answer": "1010",
    },
    {
        "topic": "Combinational Logic Circuits",
        "marks": 5,
        "difficulty": "medium",
        "question_text": "How many 2-to-1 multiplexers are required to construct a 4-to-1 multiplexer?",
        "options": ["2", "3", "4", "5"],
        "answer": "3",
    },
    {
        "topic": "K-Map & Logic Optimization",
        "marks": 5,
        "difficulty": "medium",
        "question_text": "In a Karnaugh Map, what is the maximum number of variables eliminated by an octet (group of 8 ones)?",
        "options": ["1", "2", "3", "4"],
        "answer": "3",
    },
    {
        "topic": "IoT Systems & Sensors",
        "marks": 10,
        "difficulty": "hard",
        "question_text": "Why is CoAP (Constrained Application Protocol) preferred over HTTP for resource-constrained IoT sensor nodes?",
        "options": [
            "CoAP runs over TCP with large headers",
            "CoAP runs over UDP with compact binary headers and low overhead",
            "CoAP requires a continuous TLS handshake per packet",
            "CoAP only works on desktop browsers",
        ],
        "answer": "CoAP runs over UDP with compact binary headers and low overhead",
    },
    {
        "topic": "Sequential Logic Circuits",
        "marks": 10,
        "difficulty": "hard",
        "question_text": "How many flip-flops are required to design a synchronous MOD-16 binary counter?",
        "options": ["2", "3", "4", "8"],
        "answer": "4",
    },
]


def generate_ai_questions(
    subject: str,
    topic: str,
    difficulty: str,
    marks: int,
    count: int = 2,
) -> tuple[list[dict[str, Any]], str]:
    """Generate new MCQ questions via Gemini API if GEMINI_API_KEY is set, else use offline template bank.

    Returns (questions_list, source_label).
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key:
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=api_key)
            prompt = (
                f"Generate {count} multiple-choice questions for the course '{subject}', "
                f"topic '{topic}', difficulty '{difficulty}', worth {marks} marks each. "
                "Return ONLY a JSON array of objects with keys: "
                "question_text (string), options (array of 4 strings), answer (string matching one option)."
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=prompt,
            )
            raw = (response.text or "").strip()
            if raw.startswith("```"):
                raw = raw.strip("`")
                if raw.startswith("json"):
                    raw = raw[4:].strip()
            parsed = json.loads(raw)
            if isinstance(parsed, list) and parsed:
                results = []
                for item in parsed[:count]:
                    results.append(
                        {
                            "subject": subject,
                            "topic": topic,
                            "marks": marks,
                            "difficulty": difficulty,
                            "question_text": str(item["question_text"]),
                            "options": list(item["options"])[:4],
                            "answer": str(item["answer"]),
                        }
                    )
                return results, "gemini-ai"
        except Exception:
            # Gracefully fall back to offline smart generator if API fails or is unreachable
            pass

    # Offline deterministic/curated fallback
    matching = [
        q for q in FALLBACK_BANK if q["difficulty"] == difficulty or topic.lower() in q["topic"].lower()
    ]
    if not matching:
        matching = FALLBACK_BANK
    rng = random.Random()
    picked = rng.sample(matching, k=min(count, len(matching)))
    results = [
        {
            "subject": subject,
            "topic": topic or q["topic"],
            "marks": marks,
            "difficulty": difficulty,
            "question_text": q["question_text"],
            "options": q["options"],
            "answer": q["answer"],
        }
        for q in picked
    ]
    return results, "offline-curated"
