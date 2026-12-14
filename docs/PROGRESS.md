# Development progress

Last updated on 2026-12-14. This tracker records current status. The
[master plan](MASTER_PLAN.md) preserves the original v2 roadmap and checklist.

## Stage 0 — Foundation and local setup

- [x] **0A** Initialize Git, write the [README](../README.md), add ignore
  rules, save the master plan, record [architecture decisions](DECISIONS.md)
  and create this tracker.
- [ ] **0B** Verify Python, Node.js LTS, Git, Docker and Compose locally
  and record the tested versions.
- [ ] **0C** Scaffold FastAPI, React/Vite and PostgreSQL. Add a safe
  `.env.example` and verify local secrets stay out of Git.
- [ ] **0D** Add health endpoints, lint and test commands, and CI.

Stage 0 passes when a fresh clone starts with the documented commands,
the frontend reaches the backend, the backend connects to PostgreSQL
and the smoke tests pass.

## 0A verification

- The repository copy of the master plan matches the supplied file by SHA-256.
- All local Markdown links resolve to tracked files in the initial commit.
- Git ignores `.env`, `backend/.env` and `frontend/.env.local` while allowing
  `.env.example`.
- No application tests exist yet.

## Next action — 0B

Python 3.14.5 ran by direct path, but the default `python` command failed
in the setup shell. Check command resolution and confirm that Docker can
reach its engine. Record the verified tool versions before scaffolding.

Stages 1–13 remain pending. See [section 14 of the master plan](MASTER_PLAN.md#14-stage-by-stage-implementation-plan)
for their scope and completion criteria.
