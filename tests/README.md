# Testing & Verification Guide

Run commands from the repository root.

## Offline checks (CI)

```sh
python -m compileall -q backend scripts
python -m pytest -v tests/unit
python tests/regression/verify_backend_boundaries.py
python -m scripts.evaluation.run_benchmark_suite
```

## Directory layout

- `tests/unit/`: fast offline unit tests (LangGraph Supervisor, Teaching Copilot, multi-step handoffs, Orchestrator cache, multi-tenant isolation, Tenant Admin API, Lite RAG, and offline benchmark suite).
- `tests/integration/`: cross-module smoke and live API verification (`smoke_project.py`, `verify_all_agents_health.py`, `verify_unified_chat.py`).
- `tests/regression/`: backend boundary checks, isolated PostgreSQL closed-loop regressions, and Playwright browser suites (`*.cjs`).
- `tests/{qa,exam,resume,interview,mcp}/`: module-focused end-to-end checks.
- `tests/fixtures/`: synthetic knowledge documents and offline evaluation JSONL datasets (`tests/fixtures/evaluation/`).
