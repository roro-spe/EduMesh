# EduMesh Architecture

## System context

EduMesh is a role-aware learning application. The Vue 3 client presents student and teacher workflows; the FastAPI service owns authentication, tenant scoping, APIs, agent orchestration, and workflow persistence. PostgreSQL stores users, tenant and course data, submissions, and durable task state. Milvus stores vector representations used for knowledge retrieval. A configured OpenAI-compatible provider supplies chat generation; Ollama can be used as an optional local fallback.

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

## Request and data flows

1. The client sends an authenticated request to the API. Authentication and tenant checks scope the operation to the caller's allowed records.
2. The API routes the operation to a domain workflow. Course questions retrieve scoped course material through dense and sparse vector search, with reranking where configured.
3. Agent workflows call the centralized LLM Gateway for model selection and provider access. Provider credentials are runtime configuration and must not be placed in source or public docs.
4. Short requests return through the API. Long exam, resume, or related workflows persist state and progress so worker execution can resume according to the workflow implementation.
5. Students receive learning activity, results, or feedback. Teachers can publish material, assign courses, review assessment outcomes, and use progress information to guide the next learning step.

## Components and responsibilities

| Component | Responsibility | State or dependency |
|---|---|---|
| Vue 3 frontend | Student and teacher experiences, forms, progress and results | API base URL and authenticated session |
| FastAPI API | HTTP endpoints, auth, tenant boundaries, readiness probes | PostgreSQL, configured services |
| Supervisor and domain agents | Route requests and coordinate QA, teaching, exam, interview, and resume workflows | Gateway, retrieval and optional MCP tools |
| Hybrid RAG | Fuse BGE-M3 dense and sparse matches, then rerank when configured | PostgreSQL metadata, Milvus index, local retrieval models where enabled |
| LLM Gateway | Centralize provider and model access, with configured fallback behavior | Provider credentials; optional Ollama endpoint/model |
| Durable Worker | Run long workflows and persist progress/recovery state | PostgreSQL and model access |
| Evaluation scripts | Measure retrieval, scoring, resume/interview quality and system health | Synthetic/reference datasets; optional judge model |

## Reliability and deployment boundaries

- `/health` reports process liveness. `/ready` checks dependency readiness; a live process is not proof that PostgreSQL, Milvus, migrations, and model features all work.
- PostgreSQL and Milvus are stateful. Preserve their volumes during application rollback and confirm schema compatibility before reverting an application artifact.
- `WARMUP_MODELS=false` skips startup warmup only. A feature that uses a local embedding, reranker, or classifier can still need its model files on first use.
- LLM provider fallback can keep chat available only if the fallback service and model are configured and reachable. It does not provide equivalent quality guarantees.
- Offline compilation and frontend builds do not establish live migration safety, provider availability, worker crash recovery, or full student/teacher acceptance.

## Security and tenant boundaries

Keep database, JWT, model-provider, and observability credentials in untracked environment configuration or a secret manager. Do not commit `.env.local`. API authorization and tenant-scoped data access must be checked for every new endpoint and background workflow. Logs and evaluation artifacts should use synthetic data and avoid credentials or personal learner content.

## LangGraph and stream contracts

- `backend/core/orchestrator.py` registers the Supervisor and the five domain graphs. The unified chat endpoint uses the Supervisor's decision to select business actions, Teaching Copilot, or QA. Dedicated exam, resume, and interview endpoints also retain their normal entry points.
- Teaching Copilot reads published exam scores, weak topics, review queues, and pending knowledge within the authenticated teaching scope. Drafts are schema-validated. Saving a paper draft and publishing a paper or grades are separate teacher actions.
- Unified chat retains existing routing, token, guidance, error, and completion events. Each additive `agent_trace` step has an agent, node, title, tools, summary, elapsed milliseconds, and status. Completed steps are stored with the chat turn and returned in history.
- FastMCP mounts knowledge and web search tools under `/mcp/kb` and `/mcp/web-search`. The QA graph queries the scoped Milvus index directly and uses published PostgreSQL snapshots for managed courses. It calls web search through MCP when the selected model and request allow it.
- Exam and resume workers persist task state and use PostgreSQL advisory locks to coordinate claims. Frontend progress can reconnect to persisted state. Infrastructure restart and provider recovery depend on the operational setup.
- Tenant identity derives from the authenticated account. The course, class, exam and chat queries apply tenant and role constraints. The dual-organization seed is synthetic test data.

## Validation

The repository's static checks and evaluation inventory are described in [evaluation](evaluation.md). User-facing flow summaries are in [business workflows](business-workflows.md); local setup and rollback guidance are in [deployment](deployment.md).
