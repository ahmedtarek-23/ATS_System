# ATS System

A reproducible applicant-tracking prototype that evaluates structured candidate profiles against a vacancy. It combines weighted scoring, knockout gates, experience normalization, project evidence, work-authorization review, and optional Groq-based skill taxonomy mapping.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Set-Location stage4
python b.py
python run_benchmark.py
```

The engine works without `GROQ_API_KEY` by using its deterministic skill-matching fallback. To enable the optional mapper, create `stage4/.env` locally:

```text
GROQ_API_KEY=your_key_here
```

Never commit `.env` or API keys.

## Test data

The benchmark fixtures are the small JSON files in `stage4`. The larger downloaded sources are intentionally ignored by Git. O*NET can be downloaded from https://www.onetcenter.org/database.html. The paired resume/job source and its license notes are documented in `stage4/data/resume_job_matching/README.md`.

To convert the paired CSV source into ATS-compatible JSON:

```powershell
Set-Location stage4
python convert_dataset.py --limit 25
```

This conversion creates approximate structured fields for benchmarking. It must not be interpreted as ground-truth employment, authorization, education, or language data.

## Architecture

- `stage4/b.py`: scoring engine and knockout-gate decisions.
- `stage4/llm_mapper.py`: validated optional LLM skill mapping with deterministic fallback.
- `stage4/run_benchmark.py`: engine versus manual-baseline benchmark.
- `stage4/convert_dataset.py`: external CSV-to-ATS conversion utility.
- `stage4/config.json`: vacancy criteria and scoring weights.

## Limitations

This is a decision-support prototype, not an autonomous hiring decision-maker. Public resume data may contain licensing, privacy, representativeness, and labeling limitations. Human review and legal/compliance review are required before real recruitment use.