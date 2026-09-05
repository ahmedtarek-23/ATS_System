"""Deterministic, standalone ATS rating engine."""

from __future__ import annotations

import json
import hashlib
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from llm_mapper import LLMMapper

ENGINE_VERSION = "1.1.0"


class RatingEngine:
    @staticmethod
    def _load_local_env(env_path: Path) -> None:
        if not env_path.exists():
            return
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            name = name.strip()
            value = value.strip().strip("\"'")
            if name and name not in os.environ:
                os.environ[name] = value

    def __init__(self, config_path: str = "config.json") -> None:
        path = Path(config_path)
        if not path.is_absolute():
            path = Path(__file__).resolve().parent / path
        self.config_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open(encoding="utf-8") as file:
            self.config = json.load(file)
        self._load_local_env(path.parent / ".env")
        api_key = os.getenv("GROQ_API_KEY")
        self.llm_mapper = LLMMapper(api_key)

    @staticmethod
    def _norm(value: Any) -> str:
        return re.sub(r"[^a-z0-9+#.]+", " ", str(value or "").lower()).strip()

    def _merge_roles(self, employments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        merged: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        title_rank = {"intern": 1, "junior": 2, "backend engineer": 3, "software engineer": 3, "engineer": 3, "developer": 3, "senior": 4, "staff": 5, "lead": 6, "principal": 7}
        for role in employments:
            company = str(role.get("company") or role.get("employer") or "UNKNOWN").strip()
            if company not  in merged:
                merged[company] = {"company": company, "duration_years": 0.0, "roles": [], "skills_used": [], "responsibilities": []}
                order.append(company)
            item = merged[company]
            item["duration_years"] += max(0.0, float(role.get("duration_years", 0) or 0))
            item["roles"].append(role)
            item["skills_used"] = list(dict.fromkeys(item["skills_used"] + list(role.get("skills_used", []) or [])))
            item["responsibilities"].append(str(role.get("responsibilities") or ""))
        for company in order:
            item = merged[company]
            item["highest_title"] = max((str(role.get("title") or "") for role in item["roles"]), key=lambda title: max((rank for word, rank in title_rank.items() if word in re.findall(r"[a-z]+", title.lower()) or (" " in word and word in title.lower())), default=0))
        return [merged[company] for company in order]

    @staticmethod
    def _effective_years(role: Dict[str, Any]) -> float:
        duration = max(0.0, float(role.get("duration_years", 0) or 0))
        fte_value = role.get("fte", 1)
        fte = min(1.0, max(0.0, float(1 if fte_value is None else fte_value)))
        if str(role.get("type", "FULL_TIME")).upper() == "INTERNSHIP":
            duration *= 0.5
        return duration * fte

    @classmethod
    def _experience_years(cls, employments: List[Dict[str, Any]]) -> tuple[float, float]:
        concurrent_years = sum(cls._effective_years(role) for role in employments)
        intervals = []
        for role in employments:
            try:
                start = date.fromisoformat(str(role["start_date"]))
                end = date.fromisoformat(str(role.get("end_date") or date.today()))
            except (KeyError, TypeError, ValueError):
                continue
            if end <= start:
                continue
            fte_value = role.get("fte", 1)
            factor = min(1.0, max(0.0, float(1 if fte_value is None else fte_value)))
            if str(role.get("type", "FULL_TIME")).upper() == "INTERNSHIP":
                factor *= 0.5
            intervals.append((start, end, factor))
        if not intervals:
            return concurrent_years, concurrent_years
        points = sorted({point for start, end, _ in intervals for point in (start, end)})
        union_years = 0.0
        for start, end in zip(points, points[1:]):
            factor = max((value for role_start, role_end, value in intervals if role_start <= start and end <= role_end), default=0.0)
            union_years += (end - start).days / 365.25 * factor
        return union_years, concurrent_years

    def _seniority(self, roles: List[Dict[str, Any]]) -> tuple[str, float]:
        best_level, best_score = "JUNIOR", 0.0
        for role in roles:
            text = f"{role['highest_title']} {' '.join(role['responsibilities'])}".lower()
            score = 25.0
            if any(word in text for word in ("owned", "architecture", "system design", "technical direction")):
                score += 30.0
            if any(word in text for word in ("mentored", "mentoring", "led", "cross-functional")):
                score += 20.0
            if any(word in text for word in ("senior", "staff", "lead", "principal")):
                score += 25.0
            level = "LEAD" if score >= 85 else "SENIOR" if score >= 65 else "MID" if score >= 45 else "JUNIOR"
            if score > best_score:
                best_level, best_score = level, min(100.0, score)
        return best_level, best_score

    @staticmethod
    def _work_auth(value: Any) -> str:
        normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")
        if normalized in {"authorized", "eligible_to_work", "citizen", "pr", "perm", "green_card"}:
            return "AUTHORIZED"
        if normalized in {"requires_sponsorship", "needs_sponsorship", "sponsorship_required"}:
            return "REQUIRES_SPONSORSHIP"
        if normalized in {"unauthorized", "not_authorized", "ineligible"}:
            return "UNAUTHORIZED"
        return "UNKNOWN"

    def _skill_details(self, candidate: Dict[str, Any], vacancy: Dict[str, Any]) -> List[Dict[str, Any]]:
                return self.llm_mapper.map_skills(candidate, vacancy)

    def evaluate_candidate(self, candidate: Dict[str, Any], vacancy: Dict[str, Any]) -> Dict[str, Any]:
        criteria = vacancy["criteria"]
        self._vacancy_criteria = criteria
        skill_details = self._skill_details(candidate, vacancy)
        scores: Dict[str, float] = {"technical_skills": round(sum(item["earned_percentage"] for item in skill_details), 2)}
        merged = self._merge_roles(candidate.get("employments", []) or [])
        effective_years, concurrent_years = self._experience_years(candidate.get("employments", []) or [])
        required_years = float(criteria["experience"].get("minimum_years", 0))
        duration_score = min(100.0, effective_years / required_years * 100) if required_years else 100.0
        seniority, seniority_score = self._seniority(merged)
        scores["experience"] = round(duration_score * 0.65 + seniority_score * 0.35, 2)
        education_tier = int(candidate.get("education_tier", 0) or 0)
        scores["education"] = float(criteria["education"]["tier_scores"].get(str(education_tier), 0))
        scores["projects"] = round(min(100.0, len(candidate.get("projects", []) or []) / max(1, criteria["projects"].get("minimum_projects", 1)) * 100), 2)
        scores["language"] = float(criteria["language"]["level_scores"].get(str(candidate.get("language_level", "")), 0))
        contributions = {name: round(criteria[name]["weight"] * score, 2) for name, score in scores.items()}
        auth_status = self._work_auth(candidate.get("work_authorization"))
        technical_config = criteria["technical_skills"]
        essential_skills_pass = all(
            next((item["earned_credit"] for item in skill_details if item["skill"] == skill), 0.0) >= float(rule["minimum_credit"])
            for skill, rule in technical_config.get("essential_skills", {}).items()
        )
        gates = {
            "work_authorization": (not vacancy["knockout_gates"]["requires_work_auth"]) or auth_status != "UNAUTHORIZED",
            "minimum_education": education_tier >= int(vacancy["knockout_gates"]["min_education_tier"]),
            "minimum_experience": (not criteria["experience"].get("mandatory", False)) or effective_years >= required_years,
            "technical_skills_floor": scores["technical_skills"] >= float(technical_config.get("minimum_score", 0)),
            "essential_skills": essential_skills_pass,
        }
        gate_pass = all(gates.values())
        final_score = round(sum(contributions.values()) if gate_pass else 0.0, 2)
        missing = [field for field in ("work_authorization", "education_tier", "language_level", "resume_text") if candidate.get(field) in (None, "", [])]
        confidence = round(max(0.0, 1.0 - 0.1 * len(missing) - (0.1 if candidate.get("parse_status") == "low_confidence_parse" else 0.0)), 2)
        flags = ["WORK_AUTHORIZATION_REVIEW"] if auth_status in {"UNKNOWN", "REQUIRES_SPONSORSHIP"} else []
        if missing:
            flags.append("MISSING_DATA")
        tier = "Ineligible (Failed Knockout Gate)" if not gate_pass else "Tier 1: Fast-Track Shortlist" if final_score >= 80 else "Tier 2: Recruiter Review" if final_score >= 60 else "Tier 3: Auto-Hold"
        summary = {
            "candidate": candidate.get("name"),
            "decision": tier,
            "final_score_percent": final_score,
            "dynamic_confidence_percent": round(confidence * 100, 2),
            "key_findings": [
                f"Inferred seniority: {seniority}.",
                f"Effective experience: {effective_years:.2f} years.",
                f"Work authorization: {auth_status}.",
            ],
        }
        criteria_breakdown = {
            name: {
                "assigned_weight_percent": round(criteria[name]["weight"] * 100, 2),
                "candidate_score_percent": scores[name],
                "weighted_contribution_points": contributions[name],
                "subcriteria": skill_details if name == "technical_skills" else [],
            }
            for name in scores
        }
        return {"ApplicationID": candidate.get("application_id"), "CandidateName": candidate.get("name"), "FinalScore": final_score, "Confidence": confidence, "ShortlistTier": tier, "config_sha256": self.config_sha256, "engine_version": ENGINE_VERSION, "model": self.llm_mapper.MODEL, "timestamp": datetime.now(timezone.utc).isoformat(), "Summary": summary, "KnockoutGates": {**gates, "work_auth_status": auth_status}, "CriteriaBreakdown": criteria_breakdown, "SubScores": scores, "WeightedContributions": contributions, "SkillGapMatrix": skill_details, "ExperienceEvidence": {"effective_years": round(effective_years, 2), "concurrent_experience_years": round(concurrent_years, 2), "merged_employers": merged, "inferred_seniority": seniority, "seniority_score": seniority_score}, "ReviewFlags": flags, "NormalizedProfile": {"skill_aliases_applied": True, "project_skill_factor": 0.7, "internship_factor": 0.5, "part_time_uses_fte": True}}

def main() -> None:
    base = Path(__file__).resolve().parent
    engine = RatingEngine(str(base / "config.json"))
    vacancy = engine.config
    with (base / "candidate_input.json").open(encoding="utf-8") as file:
        candidates = json.load(file)
    candidates = candidates if isinstance(candidates, list) else [candidates]
    results = []
    output_path = base / "final_results.json"
    for candidate in candidates:
        try:
            results.append(engine.evaluate_candidate(candidate, vacancy))
        except Exception as error:
            results.append({
                "candidate_id": candidate.get("application_id"),
                "error_type": type(error).__name__,
                "message": str(error),
                "config_sha256": engine.config_sha256,
                "engine_version": ENGINE_VERSION,
                "model": engine.llm_mapper.MODEL,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
        with output_path.open("w", encoding="utf-8") as file:
            json.dump({"vacancy_id": vacancy.get("vacancy_id"), "results": results}, file, indent=2)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
