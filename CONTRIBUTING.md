# Contributing

EduMesh welcomes focused bug fixes, documentation improvements, and tested feature work.

## Before opening a change

1. Open an issue or describe the problem and expected behavior in the pull request.
2. Keep changes focused and avoid committing `.env.local`, model weights, personal data, or generated build output.
3. Add or update offline checks when behavior changes. Do not make tests depend on live model, database, or search services unless clearly marked as integration checks.

## Local checks

```sh
python -m compileall -q backend scripts
python tests/regression/verify_backend_boundaries.py
cd frontend && npm ci && npm run build
```

Use `.env.example` as the configuration template. Never commit credentials, tokens, or real learner data. Describe schema changes and safe rollback steps in the pull request.
