"""Small standard-library benchmark for the ATS engine versus a manual baseline."""

import json
import math
import time
from pathlib import Path

from b import RatingEngine


BASE_DIR = Path(__file__).resolve().parent
MANUAL_TIME_MS = 2 * 60 * 1000
EXPECTED_TIERS = {
    1: "Tier 1: Fast-Track Shortlist",
    2: "Tier 1: Fast-Track Shortlist",
    3: "Ineligible (Failed Knockout Gate)",
    4: "Tier 3: Auto-Hold",
    5: "Tier 2: Recruiter Review",
    6: "Ineligible (Failed Knockout Gate)",
}


def tier_label(tier):
    if tier.startswith("Ineligible"):
        return "INELIGIBLE"
    return tier.split(":", 1)[0].replace("Tier ", "T")


def load_json(filename):
    with (BASE_DIR / filename).open(encoding="utf-8") as file:
        return json.load(file)


def manual_skill_score(candidate, vacancy):
    """Manual baseline: exact canonical names only; aliases receive no credit."""
    work = set(candidate.get("skills", []) or [])
    projects = {
        skill
        for project in candidate.get("projects", []) or []
        for skill in project.get("skills_used", []) or []
    }
    score = 0.0
    for skill, weight in vacancy["criteria"]["technical_skills"]["subcriteria"].items():
        if skill in work:
            score += weight * 100
        elif skill in projects:
            score += weight * 70
    return score


def manual_screen(candidate, vacancy):
    """Approximate a quick human screen with title inflation and rounding noise."""
    authorized = str(candidate.get("work_authorization", "")).lower() == "authorized"
    education_ok = int(candidate.get("education_tier", 0) or 0) >= vacancy["knockout_gates"]["min_education_tier"]
    if vacancy["knockout_gates"]["requires_work_auth"] and not authorized or not education_ok:
        return False, 0.0, "Ineligible (Failed Knockout Gate)"

    years = sum(float(role.get("duration_years", 0) or 0) for role in candidate.get("employments", []) or [])
    experience = min(100.0, years / vacancy["criteria"]["experience"]["minimum_years"] * 100)
    titles = " ".join(str(role.get("title", "")).lower() for role in candidate.get("employments", []) or [])
    if any(word in titles for word in ("senior", "staff", "lead", "principal")):
        experience = min(100.0, experience + 20.0)
    education = vacancy["criteria"]["education"]["tier_scores"].get(str(candidate.get("education_tier", 0)), 0)
    project_score = min(100.0, len(candidate.get("projects", []) or []) / max(1, vacancy["criteria"]["projects"]["minimum_projects"]) * 100)
    language = vacancy["criteria"]["language"]["level_scores"].get(candidate.get("language_level", ""), 0)
    score = (
        manual_skill_score(candidate, vacancy) * 0.40
        + experience * 0.30
        + education * 0.15
        + project_score * 0.10
        + language * 0.05
    )
    rounding_error = -0.10 if int(candidate["application_id"]) % 2 else 0.10
    score = max(0.0, min(100.0, score * (1.0 + rounding_error)))
    score = math.floor(score * 100 + 0.5) / 100
    tier = "Tier 1: Fast-Track Shortlist" if score >= 80 else "Tier 2: Recruiter Review" if score >= 60 else "Tier 3: Auto-Hold"
    return True, score, tier


def main():
    vacancy = load_json("vacancy.json")
    candidates = load_json("benchmark_candidates.json")
    engine = RatingEngine(str(BASE_DIR / "vacancy.json"))
    rows = []
    engine_start = time.perf_counter()

    for candidate in candidates:
        result = engine.evaluate_candidate(candidate, vacancy)
        manual_pass, manual_score, manual_tier = manual_screen(candidate, vacancy)
        expected_tier = EXPECTED_TIERS[candidate["application_id"]]
        expected_pass = not expected_tier.startswith("Ineligible")
        engine_pass = all(result["KnockoutGates"][name] for name in ("work_authorization", "minimum_education"))
        rows.append({
            "candidate_id": candidate["application_id"],
            "candidate": candidate["name"],
            "expected_tier": expected_tier,
            "engine_tier": result["ShortlistTier"],
            "manual_tier": manual_tier,
            "expected_gate_pass": expected_pass,
            "engine_gate_pass": engine_pass,
            "manual_gate_pass": manual_pass,
            "engine_gate_match": engine_pass == expected_pass,
            "manual_gate_match": manual_pass == expected_pass,
            "engine_tier_match": result["ShortlistTier"] == expected_tier,
            "manual_tier_match": manual_tier == expected_tier,
            "engine_score": result["FinalScore"],
            "manual_score": manual_score,
            "score_delta": round(result["FinalScore"] - manual_score, 2),
            "engine_ms": "",
            "manual_ms": MANUAL_TIME_MS,
        })

    engine_ms = (time.perf_counter() - engine_start) * 1000
    per_candidate_ms = engine_ms / len(candidates) if candidates else 0.0
    for row in rows:
        row["engine_ms"] = round(per_candidate_ms, 2)

    candidate_count = len(rows)
    engine_gate_accuracy = sum(row["engine_gate_match"] for row in rows) / candidate_count * 100 if candidate_count else 0.0
    manual_gate_accuracy = sum(row["manual_gate_match"] for row in rows) / candidate_count * 100 if candidate_count else 0.0
    engine_tier_agreement = sum(row["engine_tier_match"] for row in rows) / candidate_count * 100 if candidate_count else 0.0
    manual_tier_agreement = sum(row["manual_tier_match"] for row in rows) / candidate_count * 100 if candidate_count else 0.0
    benchmark_output = {
        "benchmark": {
            "vacancy_id": vacancy.get("vacancy_id"),
            "candidate_count": candidate_count,
            "manual_assumption": "2 minutes per resume",
        },
        "summary": {
            "gate_accuracy": {
                "engine_percent": round(engine_gate_accuracy, 2),
                "manual_percent": round(manual_gate_accuracy, 2),
            },
            "tier_agreement": {
                "engine_percent": round(engine_tier_agreement, 2),
                "manual_percent": round(manual_tier_agreement, 2),
            },
            "execution_time_ms": {
                "engine_total": round(engine_ms, 2),
                "engine_per_resume": round(per_candidate_ms, 2),
                "manual_total": MANUAL_TIME_MS * candidate_count,
                "manual_per_resume": MANUAL_TIME_MS,
            },
        },
        "candidates": rows,
    }
    with (BASE_DIR / "benchmark_results.json").open("w", encoding="utf-8") as file:
        json.dump(benchmark_output, file, indent=2)

    print("ATS BENCHMARK | ENGINE VS SIMULATED MANUAL SCREEN")
    print("=" * 106)
    print(f"{'ID':<3} | {'Candidate':<28} | {'Expected':<10} | {'Engine':<10} | {'Manual':<10} | {'Match':<5} | {'Score delta':>11}")
    print("-" * 106)
    for row in rows:
        match = "YES" if row["engine_tier_match"] else "NO"
        print(f"{row['candidate_id']:<3} | {row['candidate']:<28} | {tier_label(row['expected_tier']):<10} | {tier_label(row['engine_tier']):<10} | {tier_label(row['manual_tier']):<10} | {match:<5} | {row['score_delta']:>11.2f}")
    print("-" * 106)
    print("SUMMARY")
    print(f"{'Measure':<24} | {'ATS engine':>14} | {'Manual baseline':>16}")
    print("-" * 62)
    print(f"{'Gate accuracy':<24} | {engine_gate_accuracy:>13.1f}% | {manual_gate_accuracy:>15.1f}%")
    print(f"{'Tier agreement':<24} | {engine_tier_agreement:>13.1f}% | {manual_tier_agreement:>15.1f}%")
    print(f"{'Total time (ms)':<24} | {engine_ms:>14.2f} | {MANUAL_TIME_MS * len(candidates):>16,}")
    print(f"{'Time per resume (ms)':<24} | {per_candidate_ms:>14.2f} | {MANUAL_TIME_MS:>16,}")
    print("-" * 62)
    print("JSON: benchmark_results.json")


if __name__ == "__main__":
    main()
