# EduMesh：面向学习与教学的 AI 工作台

[English](README.en.md) · 中文

![EduMesh](https://img.shields.io/badge/EduMesh-learning%20workspace-42b883) ![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white) ![Vue 3](https://img.shields.io/badge/Vue-3-42b883?logo=vuedotjs&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-API-009688) ![LangGraph](https://img.shields.io/badge/LangGraph-agents-174E40) ![MCP](https://img.shields.io/badge/MCP-tools-52525B) [![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](.github/workflows/ci.yml) [![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

EduMesh 为学生和教师提供统一的 AI 学习与教学工作台。学生可以学习课程、提问、完成测验、练习面试并获得简历反馈；教师可以管理课程和班级、维护知识材料、创建考试并查看学习进展。仓库包含 Vue 3 前端、FastAPI 后端、PostgreSQL、Milvus 检索，以及可选的模型与评估服务。

## 系统架构

```mermaid
flowchart LR
  Web["Vue 3 · 学生端 / 教师端"] --> API["FastAPI · 角色与租户权限"]
  API --> Supervisor["LangGraph Supervisor · 规则与语义规划"]
  subgraph Agents["五个 LangGraph 领域图"]
    QA["QA Agent"]
    Teaching["Teaching Copilot"]
    Exam["Exam Agent"]
    Resume["Resume Agent"]
    Interview["Interview Agent"]
  end
  Supervisor --> QA
  Supervisor --> Teaching
  Supervisor --> Guide["业务引导与待确认工作流"]
  API --> Interview
  API --> Worker["考试和简历 Durable Worker"]
  Worker --> Exam
  Worker --> Resume
  Worker --> PG["PostgreSQL · 任务进度与 advisory lock"]
  Teaching --> PG
  QA --> MCP["MCP · 可选网页搜索"]
  QA --> RAG["Hybrid RAG · BGE-M3 稠密/稀疏 · 精排"]
  QA --> PG
  RAG --> MV["Milvus"]
  QA --> LLM["LLM Gateway"]
  Teaching --> LLM
  Exam --> LLM
  Resume --> LLM
  Interview --> LLM
  LLM --> Providers["DeepSeek / 已配置的本地模型"]
  Eval["离线评估 / 可选 Langfuse 观测"] -.-> LLM
```

统一聊天先由 Supervisor 规划，并支持**跨 Agent 多步接力**：
- **学生侧闭环**：如「结合我上次考试错题讲解原理并制定复习计划」→ `Supervisor → Exam 错题证据 → QA Agent (RAG 讲解) → Learning Planner (待确认草稿)`；
- **教师侧闭环**：如「分析最近考试薄弱点并出一套补测卷」→ `Supervisor → Teaching Copilot (学情统计与薄弱点聚类) → 定向组卷草稿`。

考试批改、简历审核和面试也可从各自业务入口直接进入领域图。教师须确认试卷草稿与成绩，学生须确认会写入学习计划的助手建议。完整流程参见[架构](docs/architecture.md)。

## 教学与学习闭环

```mermaid
flowchart LR
  T["教师发布课程、资料与测验"] --> S["学生学习、提问与提交答卷"]
  S --> R["AI 预评 · 教师复核并发布成绩"]
  R --> L["学生确认补学计划并复测"]
  R --> C["教师查看学情、薄弱知识点和待复核队列"]
  C --> T
  L --> J["简历迭代 · 模拟面试 · 复盘"]
```

## 功能矩阵

| 能力 | 学生 | 教师 |
|---|---|---|
| 课程与知识 | 浏览已发布课程、学习资料、课程问答 | 管理课程、班级和知识材料，配置班级课程 |
| 学习闭环 | 学习进度、练习、反馈与后续建议 | 查看学习进展并提供指导 |
| 考试 | 参加考试、查看结果与反馈 | 创建考试、审核题目与批改结果 |
| 面试与职业 | 模拟面试、报告、简历审查 | 教学助手与班级支持 |
| 质量与运营 | 获得基于可用模型的生成反馈 | 机构成员管理、租户级 AI 用量看板，以及 5 套离线评估脚本 |

## 界面预览

以下截图来自实际 Chrome 页面，业务数据和接口响应均为合成演示数据。

| 双机构登录 | 移动端登录 |
| --- | --- |
| ![双机构登录](docs/assets/login-desktop.png) | ![移动端登录](docs/assets/login-mobile.png) |

| 机构入驻 | 教师工作台 |
| --- | --- |
| ![机构入驻](docs/assets/tenant-registration.png) | ![教师工作台](docs/assets/teacher-dashboard.png) |

| 教师协作轨迹 | 学生工作台 |
| --- | --- |
| ![教师协作轨迹](docs/assets/teacher-agent-trace.png) | ![学生工作台](docs/assets/student-dashboard.png) |

## 5 分钟启动

前置条件：Python 3.12、Node.js 20+、Docker Compose。AI 生成回答需要可访问的 OpenAI 兼容模型服务；没有模型配置仍可启动应用和检查部分非生成流程。

1. 克隆仓库并创建本地配置：

   ```sh
   cp .env.example .env.local
   ```

   在 `.env.local` 中填写本机数据库凭据、`JWT_SECRET_KEY` 和所选模型服务凭据。此文件仅供本机使用，不要提交。

2. 安装后端依赖并启动 PostgreSQL、Milvus：

   ```sh
   python -m venv .venv
   # Windows PowerShell: .\.venv\Scripts\Activate.ps1
   # macOS/Linux: source .venv/bin/activate
   python -m pip install -r backend/requirements.txt
   docker compose --env-file .env.local up -d --wait postgres milvus
   ```

3. 初始化演示数据并启动 API：

   ```sh
   python -m scripts.bootstrap --seed-demo
   python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
   ```

4. 在第二个终端启动网页：

   ```sh
   cd frontend
   npm ci
   npm run dev -- --host 127.0.0.1
   ```

   打开 Vite 输出的本地地址。`/health` 与 `/ready` 可用于检查服务状态。首次启动耗时取决于本机依赖和模型配置。

### 本地演示机构

将 `ENABLE_DEMO_ACCOUNTS=true` 用于本地演示。执行带 `--seed-demo` 的 bootstrap 后，在登录页「快速体验」中选机构和角色即可填入账号。

| 机构 | 教师 | 学生 |
| --- | --- | --- |
| 启航技术学院 | `teacher_qihang` | `student_qihang` |
| 星辰全栈训练营 | `teacher_starlight` | `student_starlight` |

可用 `EDUMESH_DEMO_PASSWORD` 为本地演示设置自定义密码。公开部署请关闭演示入口并使用独立的机构帐号和数据。

### 一键全栈容器启动（Docker Compose）

除前后端本地开发启动外，仓库还提供包含 PostgreSQL、Milvus、FastAPI 后端与 Nginx+Vue 前端的全栈编排文件 [docker-compose.full.yml](docker-compose.full.yml)：

```sh
cp .env.example .env.local   # 填写 DB_USER / DB_PASSWORD / JWT_SECRET_KEY / DEEPSEEK_API_KEY
docker compose -f docker-compose.full.yml --env-file .env.local up -d --build
docker compose -f docker-compose.full.yml --env-file .env.local exec backend python -m scripts.bootstrap --seed-demo
```

启动后访问 `http://127.0.0.1:3000`（Nginx 已配置 `/api` 与 `/mcp` 的 SSE 流式反代）。

### 外部 MCP 客户端接入

EduMesh 内置 FastMCP 服务端点（`/mcp/kb` 知识库混合检索、`/mcp/web-search` 联网搜索），可直接挂载到支持 Streamable HTTP MCP 的客户端（如 Claude Desktop、Cursor 等）：

```json
{
  "mcpServers": {
    "edumesh-kb": { "url": "http://127.0.0.1:8000/mcp/kb" },
    "edumesh-web-search": { "url": "http://127.0.0.1:8000/mcp/web-search" }
  }
}
```

### Lite 与 Full 模式

- **Lite（零本地大权重）**：设置 `WARMUP_MODELS=false`、`RERANKER_ENABLED=false`，并将 `EMBEDDING_PROVIDER` 设为 `ollama`（如 `EMBEDDING_MODEL=bge-m3`）或 `openai_compatible`，即可跳过数 GB 本地 PyTorch 权重直接运行 RAG 检索与聊天。
- **Full（完整本地精排）**：保持 `WARMUP_MODELS=true`、`EMBEDDING_PROVIDER=local_bge`、`RERANKER_ENABLED=true`，准备本地 BGE-M3 / BGE-Reranker / MiniLM 权重。多实例生产部署可将 `CHECKPOINTER_BACKEND=postgres` 以持久化 LangGraph 会话检查点。

## 离线评测基准（可复现）

仓库内置合成评测数据集（`tests/fixtures/evaluation/*.jsonl`），执行 `python -m scripts.evaluation.run_benchmark_suite` 即可复现以下基线指标（生产业务质量需使用脱敏真实样本重新评测）：

| 评估模块 | 样本量 | 核心指标 | 复现脚本 |
|---|---:|---|---|
| 试卷预批基线（`exam_baseline`） | 12 | `MAE = 0.46`，`RMSE = 0.63`，`QWK = 0.949` | `eval_exam_baseline.py` |
| 简历评分稳定性（`resume_consistency`） | 6 × 3 | 卷内标准差 `0.82`，三档均分 `55.0 / 76.0 / 90.5`（单调递增） | `eval_resume_consistency.py` |
| 模拟面试流程完整性（`interview_quality`） | 5 | 阶段完整率 `100%`（热身→技术→项目→反问→报告） | `eval_interview_quality.py` |
| 系统延迟与降级（`system_health`） | 15 | 均值 `864 ms`，`P95 = 1580 ms`，错误率 `0%`，降级率 `6.7%` | `eval_system_health.py` |

## 检查与文档

```sh
python -m compileall -q backend scripts
python -m pytest -q tests/unit
python tests/regression/verify_backend_boundaries.py
python -m scripts.evaluation.run_benchmark_suite
cd frontend && npm ci && npm run build
```

这些检查不代表真实外部模型、生产数据迁移或完整业务验收已通过。更多说明见[架构](docs/architecture.md)、[业务流程](docs/business-workflows.md)、[部署](docs/deployment.md)和[评估](docs/evaluation.md)。
