# EduMesh Evaluation

## Current validation surface

CI compiles Python modules, checks backend import boundaries, installs frontend dependencies from the lockfile, and builds the Vue application. These checks establish static/build health only. They do not establish live database migration safety, model quality, worker recovery, or complete user acceptance.

## Evaluation scripts & reproducible offline benchmark

The `scripts/evaluation/` directory contains checks for QA retrieval, exam scoring baselines, resume consistency, interview quality, and system health. Synthetic JSONL fixtures live under `tests/fixtures/evaluation/`.

Run all deterministic offline evaluators in one command:

```sh
python -m scripts.evaluation.run_benchmark_suite
```

Baseline results on the included synthetic fixtures:
- `exam_baseline` (12 samples): `MAE = 0.46`, `RMSE = 0.63`, `QWK = 0.949`
- `resume_consistency` (6 resumes × 3 runs): `mean_within_resume_stddev = 0.82`, tier means `55.0 / 76.0 / 90.5` (`tiers_in_order = true`)
- `interview_quality` (5 sessions): `complete_rate = 100%`
- `system_health` (15 requests): `mean = 864 ms`, `P95 = 1580 ms`, `error_rate = 0%`, `fallback_rate = 6.7%`

QA RAGAS evaluation (`eval_qa_ragas.py`) and LLM-as-a-Judge interview scoring (`eval_interview_quality.py --judge-model ...`) require optional packages (`backend/requirements-evaluation.txt`) or a configured model endpoint.

## Recommended acceptance evidence

1. Run offline compilation and boundary checks, then frontend build.
2. In a disposable environment, verify database migrations and `/ready` against PostgreSQL and Milvus.
3. Exercise student and teacher workflows with synthetic accounts and data.
4. Evaluate model outputs against instructor-reviewed references and record provider/model/version, latency, error and fallback rates.
5. Keep real learner content and credentials out of test artifacts and telemetry.

No real provider, production database, or full acceptance result is claimed by this document.
