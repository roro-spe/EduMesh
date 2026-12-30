# EduMesh: an AI workspace for learning and teaching

[中文](README.md) · English

![EduMesh](https://img.shields.io/badge/EduMesh-learning%20workspace-42b883) ![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white) ![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-API-009688) ![LangGraph](https://img.shields.io/badge/LangGraph-agents-174E40) ![MCP](https://img.shields.io/badge/MCP-tools-52525B) [![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](.github/workflows/ci.yml) [![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

EduMesh gives students and teachers a shared AI learning and teaching workspace. Students can study courses, ask questions, take assessments, practice interviews, and receive resume feedback. Teachers can manage courses and classes, curate knowledge materials, create exams, and review learning progress. The repository includes a Vue 3 frontend, a FastAPI backend, PostgreSQL, Milvus retrieval, and optional model and evaluation services.

## System architecture

```mermaid
flowchart LR
  Web["Vue 3 · student and teacher workspaces"] --> API["FastAPI · role and tenant scope"]
  API --> Supervisor["LangGraph Supervisor · rules and semantic planning"]
  subgraph Agents["Five LangGraph domain graphs"]
    QA["QA Agent"]
    Teaching["Teaching Copilot"]
    Exam["Exam Agent"]
    Resume["Resume Agent"]
    Interview["Interview Agent"]
  end
  Supervisor --> QA
  Supervisor --> Teaching
  Supervisor --> Guide["Navigation and confirmation workflows"]
  API --> Interview
  API --> Worker["Durable workers for exams and resumes"]
  Worker --> Exam
  Worker --> Resume
  Worker --> PG["PostgreSQL · job progress and advisory locks"]
  Teaching --> PG
  QA --> MCP["MCP · optional web search"]
  QA --> RAG["Hybrid RAG · BGE-M3 dense/sparse retrieval and reranking"]
  QA --> PG
  RAG --> MV["Milvus"]
  QA --> LLM["LLM Gateway"]
  Teaching --> LLM
  Exam --> LLM
  Resume --> LLM
  Interview --> LLM
  LLM --> Providers["DeepSeek / configured local model"]
  Eval["Offline evaluation / optional Langfuse traces"] -.-> LLM
```

The Supervisor plans unified chat requests and orchestrates **multi-step cross-agent handoffs**:
- **Student loop**: e.g. *"Explain the concurrency concepts I missed in my last exam and build a study plan"* → `Supervisor → Exam weak-point evidence → QA Agent (RAG explanation) → Learning Planner (HITL confirmation drafts)`.
- **Teacher loop**: e.g. *"Analyze weak topics from the latest exam and draft a remedial quiz"* → `Supervisor → Teaching Copilot (cohort analytics & weak-topic clustering) → targeted paper draft`.

Exam grading, resume review, and interviews also use dedicated entry points. Teachers review paper drafts and confirm grades; students confirm assistant suggestions before writing to their learning plans. See the [architecture guide](docs/architecture.md) for details.

## Teaching and learning loop

```mermaid
flowchart LR
  T["Teachers publish courses, material, and exams"] --> S["Students study, ask questions, and submit answers"]
  S --> R["AI pre-grading · teacher review and release"]
  R --> L["Students confirm remediation plans and retake tests"]
  R --> C["Teachers review weak topics and the review queue"]
  C --> T
  L --> J["Resume revisions · mock interviews · reflection"]
```

## Feature matrix

| Capability | Student | Teacher |
|---|---|---|
| Courses and knowledge | Browse published courses, study materials, and ask course questions | Manage courses, classes, and knowledge materials; assign courses to classes |
| Learning loop | Track progress, practice, get feedback, and see next-step suggestions | Review learning progress and provide guidance |
| Exams | Take exams and review results and feedback | Create exams and review questions and grading results |
| Interviews and career | Practice interviews, view reports, and get resume reviews | Use teaching support for classroom workflows |
| Quality and operations | Receive generated feedback when models are available | Organization member management, tenant-scoped AI usage dashboard, and 5 evaluation scripts |

## Screenshots

These Chrome captures show the running UI with synthetic records and API responses.

| Two-tenant login | Mobile login |
| --- | --- |
| ![Two-tenant login](docs/assets/login-desktop.png) | ![Mobile login](docs/assets/login-mobile.png) |

| Organization registration | Teacher dashboard |
| --- | --- |
| ![Organization registration](docs/assets/tenant-registration.png) | ![Teacher dashboard](docs/assets/teacher-dashboard.png) |

| Teacher execution trace | Student dashboard |
| --- | --- |
| ![Teacher execution trace](docs/assets/teacher-agent-trace.png) | ![Student dashboard](docs/assets/student-dashboard.png) |

## Get started in 5 minutes

Prerequisites: Python 3.12, Node.js 20+, and Docker Compose. Generated AI answers require an accessible OpenAI-compatible model service. The app and some non-generative flows can start without model configuration.

1. Clone the repository and create local configuration:

   ```sh
   cp .env.example .env.local
   ```

   Set local database credentials, `JWT_SECRET_KEY`, and credentials for the selected model service in `.env.local`. Keep this file local and do not commit it.

2. Install backend dependencies and start PostgreSQL and Milvus:

   ```sh
   python -m venv .venv
   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   # macOS/Linux: source .venv/bin/activate
   python -m pip install -r backend/requirements.txt
   docker compose --env-file .env.local up -d --wait postgres milvus
   ```

3. Seed demo data and start the API:

   ```sh
   python -m scripts.bootstrap --seed-demo
   python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
   ```

4. In a second terminal, start the web app:

   ```sh
   cd frontend
   npm ci
   npm run dev -- --host 127.0.0.1
   ```

   Open the local URL printed by Vite. `/health` and `/ready` can check service status. First startup time depends on local dependencies and model configuration.

### Local demo organizations

Set `ENABLE_DEMO_ACCOUNTS=true` for local demos. After running bootstrap with `--seed-demo`, select an organization and role on the login page to fill in the account.

| Organization | Teacher | Student |
| --- | --- | --- |
| Qihang Tech Academy | `teacher_qihang` | `student_qihang` |
| Starlight Full-Stack Bootcamp | `teacher_starlight` | `student_starlight` |

Use `EDUMESH_DEMO_PASSWORD` to set a custom password for local demos. Disable demo accounts on public deployments and use separate organization accounts and data.

### One-command full-stack Docker Compose

Alongside local dev startup, [docker-compose.full.yml](docker-compose.full.yml) packages PostgreSQL, Milvus, the FastAPI backend, and the Nginx-served Vue 3 frontend with SSE proxy support:

```sh
cp .env.example .env.local   # fill DB_USER / DB_PASSWORD / JWT_SECRET_KEY / DEEPSEEK_API_KEY
docker compose -f docker-compose.full.yml --env-file .env.local up -d --build
docker compose -f docker-compose.full.yml --env-file .env.local exec backend python -m scripts.bootstrap --seed-demo
```

Open `http://127.0.0.1:3000` once healthy.

### External MCP client integration

EduMesh exposes FastMCP Streamable HTTP endpoints (`/mcp/kb` for hybrid knowledge retrieval and `/mcp/web-search` for web search) that external MCP clients (such as Claude Desktop or Cursor) can mount directly:

```json
{
  "mcpServers": {
    "edumesh-kb": { "url": "http://127.0.0.1:8000/mcp/kb" },
    "edumesh-web-search": { "url": "http://127.0.0.1:8000/mcp/web-search" }
  }
}
```

### Lite and Full modes

- **Lite (zero local weights)**: set `WARMUP_MODELS=false`, `RERANKER_ENABLED=false`, and `EMBEDDING_PROVIDER=ollama` (e.g. `EMBEDDING_MODEL=bge-m3`) or `openai_compatible` to run retrieval and chat without downloading multi-GB local PyTorch weights.
- **Full (local cross-encoder reranking)**: keep `WARMUP_MODELS=true`, `EMBEDDING_PROVIDER=local_bge`, and `RERANKER_ENABLED=true`. For multi-instance deployments, set `CHECKPOINTER_BACKEND=postgres` to persist LangGraph checkpoints in PostgreSQL.

## Reproducible offline benchmarks

Synthetic benchmark fixtures are included under `tests/fixtures/evaluation/*.jsonl`. Run `python -m scripts.evaluation.run_benchmark_suite` to reproduce these baseline numbers locally (production quality should be evaluated on sanitized real datasets):

| Suite | Samples | Baseline Metrics | Script |
|---|---:|---|---|
| Exam grading (`exam_baseline`) | 12 | `MAE = 0.46`, `RMSE = 0.63`, `QWK = 0.949` | `eval_exam_baseline.py` |
| Resume consistency (`resume_consistency`) | 6 × 3 | Within-resume stddev `0.82`, tier means `55.0 / 76.0 / 90.5` (`tiers_in_order = true`) | `eval_resume_consistency.py` |
| Interview stages (`interview_quality`) | 5 | Stage completion rate `100%` | `eval_interview_quality.py` |
| System health (`system_health`) | 15 | Mean `864 ms`, `P95 = 1580 ms`, error rate `0%`, fallback rate `6.7%` | `eval_system_health.py` |

## Checks and documentation

```sh
python -m compileall -q backend scripts
python -m pytest -q tests/unit
python tests/regression/verify_backend_boundaries.py
python -m scripts.evaluation.run_benchmark_suite
cd frontend && npm ci && npm run build
```

These checks do not establish that real external models, production data migrations, or full business acceptance have passed. See [architecture](docs/architecture.md), [business workflows](docs/business-workflows.md), [deployment](docs/deployment.md), and [evaluation](docs/evaluation.md).
