# LedgerFlow v2

AI-powered accounting automation for Indian Chartered Accountants. LedgerFlow turns invoices
(PDF/image) into **TallyPrime-ready** output: it reads each document with OCR + an LLM, applies
GST accounting logic in deterministic code, and exports Tally-importable XML/XLSX.

> **Status:** Phase-0 — design complete, implementation not started. This directory currently
> contains the engineering documentation; the code is migrated from `../v1-finance` in Phase-0.

---

## Start here

All the reasoning behind this codebase lives in **[docs/](docs/)**:

- **[docs/README.md](docs/README.md)** — documentation map + the versioning model
- **[docs/principles.md](docs/principles.md)** — the durable engineering rules (read first)
- **[docs/architecture.md](docs/architecture.md)** — system design, service split, capacity/cost
- **[docs/decisions/](docs/decisions/)** — Architecture Decision Records (the *why*)
- **[docs/hypotheses.md](docs/hypotheses.md)** — assumptions we're validating
- **[docs/phases/phase-0/](docs/phases/phase-0/implementation.md)** — what we're building now
- **[docs/glossary.md](docs/glossary.md)** — GST + architecture terms

---

## Core idea

> **The reader reads, the code decides.**

The AI/OCR layer only extracts what is *printed* on a document. All accounting judgement — nature
of transaction, GST tax, ledger selection, the balanced journal — is done by deterministic,
auditable code. This is what a CA can trust and sign off (see
[principles.md §P4](docs/principles.md)).

---

## Planned structure

The repo is a monorepo of independently-deployable units plus shared code and deployment config
(see [ADR-0001](docs/decisions/0001-monorepo-structure.md)):

```
v2-finance/
├─ client/        # Next.js frontend              → Vercel
├─ server/        # core accounting API (FastAPI)  → Railway
├─ services/
│   └─ ocr/       # OCR + LLM extraction service   → Cloud Run
│   # future: worker/, tally/, gst-portal/
├─ shared/        # shared Python contracts (the reading exchanged between server & ocr)
├─ deploy/        # platform configs ONLY (railway/ cloudrun/ vercel/ env/)
├─ docs/          # engineering documentation (you are here)
├─ assets/        # sample invoices, reference files
├─ docker-compose.yml   # local dev: run all services together
├─ Makefile
└─ README.md
```

Only `docs/` exists today; the rest is created during the Phase-0 migration
([plan](docs/phases/phase-0/implementation.md)).

---

## Architecture in one line

```
client (Vercel) → server (Railway): CRUD · classify · validate · exports
                        │ InvoiceExtractor port
                        ▼
                 services/ocr (Cloud Run): rasterize → Vision → skew → Gemini → reading
                        │
                 Google Cloud Vision + Gemini (Vertex AI)
```

The code is **deployment-platform-independent**: the container is the portability boundary and
config is the only thing that knows a platform. Moving hosts is a `deploy/` + env change, never a
code change ([§P1](docs/principles.md), [ADR-0002](docs/decisions/0002-deployment-independence.md)).

---

## Scale & cost (target, estimated)

100 CAs × ~200 invoices/day ≈ **20,000/day** (~440–600k/month). Google quotas give ~10× headroom;
the real design concerns are **cost** (~$1,300–2,500/month) and **per-tenant fairness** on the
shared worker pool. Details and sources in
[architecture.md §5](docs/architecture.md) and [hypotheses.md](docs/hypotheses.md).

---

## Getting started (local dev)

### Run the backend with Docker Compose

The compose file brings up the **server** (FastAPI, OCR in-process), **Postgres** (system-of-record
+ RLS, ADR-0013) and **Redis** (server-side sessions, ADR-0015). The server runs
`alembic upgrade head` on startup, so the schema is current before it serves.

```bash
docker compose up --build
```

- API: http://localhost:8000 (health: `GET /api/health`)
- Postgres: `localhost:5432` (`ledgerflow` / `ledgerflow`, db `ledgerflow`)
- Redis: `localhost:6379`

Stop and wipe local data (drops the Postgres + Redis volumes):

```bash
docker compose down -v
```

### Run the backend without Docker

Needs a reachable Postgres and Redis (point `DATABASE_URL` / `REDIS_URL` at them), then:

```bash
pip install -r server/requirements.txt -r server/requirements-dev.txt
alembic -c server/alembic.ini upgrade head
make dev          # uvicorn app.main:app --reload --port 8000
```

### Configuration

All config is environment variables (12-factor, P2) — copy and fill
[`deploy/env/server.env.example`](deploy/env/server.env.example). The ones that matter for auth:

| Var | Purpose |
|---|---|
| `DATABASE_URL` | Postgres system-of-record (ADR-0013) |
| `REDIS_URL` | Redis session store (ADR-0015) |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` / `OAUTH_REDIRECT_URI` | Google OAuth 2.0 sign-in |
| `SESSION_SECRET`, `SESSION_*` | session cookie signing + attributes |
| `EMAIL_PROVIDER` (`log`\|`resend`), `RESEND_API_KEY`, `EMAIL_FROM` | invite email (ADR-0018) |
| `APP_BASE_URL` | frontend base, used to build invite links |

In dev, `EMAIL_PROVIDER=log` prints invites instead of sending them, so onboarding works with no
email provider configured.

### Making someone a platform admin

Platform admins see the **Admin** area (all organizations, suspension, audit). The flag is granted
only from the command line, to someone who has already signed in once.

> **Check the target first.** These commands act on `DATABASE_URL`, and the repo `.env` points at
> production. Each run prints `host/dbname`; `grant` and `revoke` then ask you to type the database
> name.

```bash
make admin-grant EMAIL=someone@example.com
make admin-revoke EMAIL=someone@example.com
make admin-list
```

For a local database, set it explicitly:

```bash
DATABASE_URL=postgresql+psycopg://ledgerapp:ledgerapp@localhost:5544/ledgerflow_dev make admin-list
```

In the deployed server container (no `make` there), run the module itself:

```bash
python -m app.admin_cli grant someone@example.com
```

`--yes` skips the prompt. `revoke` refuses to remove the last admin unless `--force` is given.
Run the migration (`alembic upgrade head`) before the first grant.

### Tests

```bash
pip install -r server/requirements.txt -r server/requirements-dev.txt
# Integration tests need a Postgres; point TEST_DATABASE_URL at an empty database.
TEST_DATABASE_URL=postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow_test pytest
```
