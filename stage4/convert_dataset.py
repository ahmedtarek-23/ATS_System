"""Convert paired resume/job CSV data into the ATS JSON input format."""

from __future__ import annotations

import argparse
import ast
import csv
import json
from pathlib import Path
from typing import Any


def parse_list(value: str) -> list[str]:
    if not value:
        return []
    try:
        parsed = ast.literal_eval(value)
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    except (SyntaxError, ValueError):
        pass
    return [item.strip() for item in value.split(",") if item.strip()]


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def build_candidate(row: dict[str, str], index: int) -> dict[str, Any]:
    years = max(0.0, float(row.get("years_experience") or 0))
    skills = parse_list(row.get("clean_skills_json", "")) or parse_list(row.get("clean_skills", ""))
    target = row.get("target_position") or row.get("inferred_category") or "Candidate"
    return {
        "application_id": row.get("candidate_id") or index,
        "name": f"Dataset Candidate {row.get('candidate_id') or index}",
        "work_authorization": "Authorized",
        "education_tier": 1 if row.get("education_text") else 0,
        "skills": skills,
        "projects": [],
        "employments": [{
            "company": "Dataset employer",
            "title": target,
            "duration_years": years,
            "fte": 1.0,
            "type": "FULL_TIME",
            "skills_used": skills,
            "responsibilities": row.get("experience_text", ""),
        }],
        "resume_text": row.get("resume_text", ""),
        "language_level": "B2",
        "parse_status": "clean",
    }


def build_vacancy(row: dict[str, str], index: int) -> dict[str, Any]:
    skills = parse_list(row.get("clean_skills_json", "")) or parse_list(row.get("clean_skills", ""))
    skills = skills[:10]
    weights = {skill: round(1 / len(skills), 4) for skill in skills} if skills else {"General": 1.0}
    return {
        "vacancy_id": f"DATASET-{row.get('job_id') or index}",
        "title": row.get("job_title") or "Dataset vacancy",
        "knockout_gates": {"requires_work_auth": True, "min_education_tier": 0},
        "criteria": {
            "technical_skills": {"weight": 0.40, "minimum_score": 0, "subcriteria": weights, "essential_skills": {}},
            "experience": {"weight": 0.30, "minimum_years": float(row.get("years_required") or 0), "mandatory": False},
            "education": {"weight": 0.15, "tier_scores": {"0": 0, "1": 70, "2": 85, "3": 100}},
            "projects": {"weight": 0.10, "minimum_projects": 1},
            "language": {"weight": 0.05, "level_scores": {"A1": 10, "A2": 30, "B1": 50, "B2": 65, "C1": 85, "C2": 100}},
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data/resume_job_matching"))
    parser.add_argument("--output-dir", type=Path, default=Path("converted"))
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()

    candidates = read_rows(args.data_dir / "cv.csv")[:args.limit]
    vacancies = read_rows(args.data_dir / "job.csv")[:1]
    if not vacancies:
        raise SystemExit("job.csv does not contain any vacancies")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "candidate_input.json").write_text(json.dumps([build_candidate(row, i) for i, row in enumerate(candidates, 1)], indent=2), encoding="utf-8")
    (args.output_dir / "vacancy.json").write_text(json.dumps(build_vacancy(vacancies[0], 1), indent=2), encoding="utf-8")
    print(f"Converted {len(candidates)} candidates and 1 vacancy into {args.output_dir}")


if __name__ == "__main__":
    main()