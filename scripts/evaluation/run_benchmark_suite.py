"""Run all deterministic offline evaluation benchmarks on synthetic fixtures."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.evaluation.common import load_rows
from scripts.evaluation.eval_exam_baseline import evaluate as eval_exam
from scripts.evaluation.eval_interview_quality import evaluate as eval_interview
from scripts.evaluation.eval_resume_consistency import evaluate as eval_resume
from scripts.evaluation.eval_system_health import evaluate as eval_health

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "evaluation"


def run_all(fixtures_dir: Path = FIXTURES) -> dict:
    return {
        "exam_baseline": eval_exam(load_rows(fixtures_dir / "exam_baseline.jsonl")),
        "resume_consistency": eval_resume(load_rows(fixtures_dir / "resume_consistency.jsonl")),
        "interview_quality": eval_interview(load_rows(fixtures_dir / "interview_quality.jsonl")),
        "system_health": eval_health(load_rows(fixtures_dir / "system_health.jsonl")),
    }


if __name__ == "__main__":
    print(json.dumps(run_all(), ensure_ascii=False, indent=2))
