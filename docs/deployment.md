# Deployment Guide

## Prerequisites

Python 3.12, Node.js 20 or later, Docker Compose, PostgreSQL, Milvus, and an OpenAI-compatible chat provider. Ollama is optional. Store runtime configuration in an untracked `.env.local` created from `.env.example`.

## Initial deployment

1. Install backend dependencies with `python -m pip install -r backend/requirements.txt` and frontend dependencies with `cd frontend && npm ci`.
2. Configure `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `JWT_SECRET_KEY`, and provider settings. Use a unique strong JWT secret.
3. Start stateful dependencies with `docker compose --env-file .env.local up -d --wait postgres milvus`.
4. For an isolated local demo database, run `python -m scripts.bootstrap --seed-demo` to apply migrations and seed the two demo organizations. Use `EDUMESH_DEMO_PASSWORD` to set a custom demo password at first seeding. Set `ENABLE_DEMO_ACCOUNTS=false` outside demo environments and keep demo users out of production databases.
5. Start the API with `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`. Start the UI with `npm run dev -- --host 127.0.0.1` from `frontend` for development.
6. Check `GET /health` and `GET /ready`. Validate login and a representative workflow for each role before directing users to the release.

## Full-stack Docker Compose

To run PostgreSQL, Milvus, FastAPI backend, and Nginx-served Vue 3 frontend together in containers:

```sh
docker compose -f docker-compose.full.yml --env-file .env.local up -d --build
docker compose -f docker-compose.full.yml --env-file .env.local exec backend python -m scripts.bootstrap --seed-demo
```

Open `http://127.0.0.1:3000`. `deploy/nginx.conf` proxies `/api` and `/mcp` with `proxy_buffering off` for SSE streams.

## Lite and Full

Set `WARMUP_MODELS=false`, `RERANKER_ENABLED=false`, and `EMBEDDING_PROVIDER=ollama` (or `openai_compatible`) to run RAG retrieval without downloading local PyTorch weights. Full mode uses `WARMUP_MODELS=true`, `EMBEDDING_PROVIDER=local_bge`, and `RERANKER_ENABLED=true`. For multi-instance LangGraph state persistence, set `CHECKPOINTER_BACKEND=postgres`. Chat fallback can use Ollama with `OLLAMA_BASE_URL` and `OLLAMA_MODEL`; run `python -m scripts.download_models` where Ollama CLI is installed.

## Rollback

1. Stop routing new traffic to the release and preserve API, worker, and database logs.
2. Stop the API and workers. Keep PostgreSQL and Milvus volumes intact.
3. Restore the previous application artifact and its compatible configuration; do not roll back schema changes until compatibility is confirmed.
4. Restart API and workers, then check `/health`, `/ready`, login, course access, and one representative workflow.
5. If the previous artifact is incompatible with the current schema, stop and restore a verified database backup using the database operator's approved procedure. Do not delete or recreate volumes as an ad hoc rollback.

This repository does not define a production deployment target or automated database backup schedule; both remain deployment-specific requirements.
