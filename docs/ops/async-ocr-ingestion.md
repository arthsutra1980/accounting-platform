# Runbook: asynchronous OCR ingestion

How to run, configure and operate the ingestion pipeline built in plan 0007. For how it works, see
[the ingestion flow](../accounting-engine.md#documents-asynchronous-ingestion). Decisions:
[ADR-0022](../decisions/0022-object-storage.md), [ADR-0023](../decisions/0023-redis-queue.md),
[ADR-0024](../decisions/0024-ocr-service.md).

> **Status:** the in-process path is covered by the test suite. The real `redis` + `http` + `r2` path
> **has not been run end to end.** The staging run is pending the operator's choice of host. Read
> [Not yet verified](#not-yet-verified) before relying on it.

> **Client dependency:** `POST /extract` and `POST /import/gstr2a` now answer `202` with `queued`
> documents and no invoices. The web client does not handle this yet (plan 0007 step E.1 is open).
> Do not deploy this backend to users until a client that polls `GET /documents` ships with it.

## What runs

| Piece | What it is | Start command | Needed when |
|---|---|---|---|
| API | FastAPI core | `uvicorn app.main:app` | always |
| Worker | RQ consumer of the `extraction` queue | `python -m app.worker` | `queue: redis` |
| Sweep | Recovers lost jobs, then exits | `python -m app.requeue_stale` | schedule it in production |
| OCR service | Vision + Gemini reading, no accounting | `uvicorn service.app:app` | `ocr_mode: http` |
| Queue Redis | Dedicated Redis for the queue | managed or self-run | `queue: redis` |
| Cloudflare R2 | Private bucket for originals | managed | `storage_backend: r2` |
| Postgres, sessions Redis | As before | | always |

The API, worker and sweep are the same code and image with different start commands.

## Two profiles

| Setting | Local / tests (default) | Production |
|---|---|---|
| `storage_backend` | `local` | `r2` |
| `ocr_mode` | `in_process` | `http` |
| `queue` | `inline` | `redis` |
| `ocr_service_url` | `""` | the OCR service's base URL, without `/extract` |

With the defaults there is no worker, queue Redis, R2 or OCR service: the API process runs each job
itself once the upload is committed. Use `inline` for development and tests, not production.

The three switches are independent. A worker on another machine cannot read the API's `local`
storage, so `queue: redis` across machines needs `r2` (or a shared disk at the same `storage_dir`).

## Configuration

Precedence, first wins: **real environment variable > `.env` > `config.yaml` > code default**.
`.env` and `config.yaml` are each read from the repo root and from `server/`; the `server/` file wins.
A key set in `.env` overrides `config.yaml`, so remove it from `.env` to control it from the YAML.

**`config.yaml`** (non-sensitive; template: [config.example.yaml](../../config.example.yaml)):

```yaml
storage_backend: r2
ocr_mode: http
ocr_service_url: https://ocr.internal.example.com
queue: redis
```

**`.env` or the platform's secret store** (never `config.yaml`):

| Secret | API | Worker and sweep | OCR service |
|---|---|---|---|
| `DATABASE_URL` | yes | yes | no |
| `REDIS_URL`, `SESSION_SECRET`, OAuth and email secrets | yes | no | no |
| `QUEUE_REDIS_URL` | yes | yes | no |
| `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY` | yes | yes | no |
| `R2_ENDPOINT`, or `R2_ACCOUNT_ID` to derive it | yes | yes | no |
| `OCR_SERVICE_SECRET` | yes, see note | yes | yes, same value |

With `ocr_mode: http` and `queue: redis`, only the worker calls the OCR service. Giving the API the
same OCR settings keeps the two configurations identical, and the sweep needs them if it is ever run
with `queue: inline`.

**Containers:** the server image does not contain the root `config.yaml`, and
[server/Dockerfile](../../server/Dockerfile) sets `OCR_MODE=in_process` as a real environment
variable, which beats any file. In containers, set every switch as an environment variable:
`STORAGE_BACKEND=r2`, `OCR_MODE=http`, `OCR_SERVICE_URL=…`, `QUEUE=redis`. Give the API and the
worker the same values.

> **Warning: keep secrets out of the server image.** `.dockerignore` excludes only the **root**
> `.env`. A `server/.env` (or `server/config.yaml`) in the build directory is copied into the image.
> Build from a clean checkout, or move those files out first.

The OCR service reads **process environment variables only**. It does not load `.env` or
`config.yaml`.

## Set up the infrastructure

### Cloudflare R2

1. Create a bucket. Keep it **private**: no public access, no `r2.dev` URL, no public custom domain.
2. Create an API token with object read and write access, limited to that bucket.
3. Set the `R2_*` secrets on the API and the worker.

References saved by one backend cannot be read through the other: R2 refuses `local:` references.
Switching an environment that already holds documents does **not** move them. Before switching, make
sure no document is `queued` or `processing`. Older originals need a file copy and a reference
rewrite, which has no tool yet.

### Queue Redis

- Use a Redis **dedicated to the queue**, with a stable TCP connection (`redis://` or `rediss://`).
  Workers block on it, so an HTTP-first serverless Redis is a poor fit. Do not reuse `REDIS_URL`.
- Set `maxmemory-policy noeviction`, so queued jobs are never evicted.
- Turn on persistence (AOF). If it still loses jobs, the sweep re-queues them from Postgres.
- Keep it on a private network, with authentication. Anyone who can write to an RQ queue can run
  code in the worker.

### Database

Apply migrations up to the head (`b3f7a9d21c84`) **before** deploying this code; see
[Apply the migration](#apply-the-migration-to-production).

## Run it

Install dependencies and set the import path from the repo root:

```bash
pip install -r server/requirements.txt
```

```bash
export PYTHONPATH="$PWD:$PWD/server:$PWD/services/ocr"
```

### API

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### Worker

```bash
python -m app.worker
```

One worker process handles one job at a time; start more processes to raise throughput. Keep the
total within the Vision and Gemini quota, since nothing else limits concurrency and there is no
per-company fairness. The command runs RQ's scheduler, which the delayed retries need. On `SIGTERM`
or `SIGINT` the worker finishes its current job and exits. If the platform kills it sooner, the sweep
recovers the document. A job may run for up to 20 minutes.

On macOS (local development) the worker runs jobs in-process instead of forking, because forked
children crash on their first DNS lookup. A job that crashes the process then takes the worker down
with it, so restart the worker. Production on Linux forks one work-horse per job as normal.

### Sweep

```bash
python -m app.requeue_stale
```

**Nothing schedules this for you.** Run it every 5 minutes with cron or the platform's scheduler,
with the same environment as the worker. For example:

```cron
*/5 * * * * cd /srv/ledgerflow && PYTHONPATH=.:server:services/ocr .venv/bin/python -m app.requeue_stale >> /var/log/ledgerflow/requeue.log 2>&1
```

With `queue: inline`, the sweep reads the recovered documents itself, so it needs the reader's
dependencies and credentials.

### OCR service

From a checkout, with the same `PYTHONPATH` and its own dependencies:

```bash
pip install -r services/ocr/requirements.txt
```

```bash
uvicorn service.app:app --host 0.0.0.0 --port 8100
```

As a container (the build context is the **repo root**):

```bash
docker build -f services/ocr/Dockerfile -t ledgerflow-ocr .
```

```bash
docker run -p 8100:8000 -e OCR_SERVICE_SECRET -e GOOGLE_APPLICATION_CREDENTIALS=/secrets/gcp-key.json -e GOOGLE_CLOUD_PROJECT -e LEDGERFLOW_LLM_MODEL -v /path/to/gcp-key.json:/secrets/gcp-key.json:ro ledgerflow-ocr
```

| Variable | Meaning |
|---|---|
| `OCR_SERVICE_SECRET` | Required. With none set, every request except `/healthz` is refused |
| `GOOGLE_APPLICATION_CREDENTIALS` | Key file path. Leave unset on Cloud Run and use the runtime service account |
| `GOOGLE_CLOUD_PROJECT` | Google Cloud project |
| `LEDGERFLOW_LLM_MODEL` | **Set this to a model that is currently available.** The default on this branch is `gemini-2.5-flash`, which the project has recorded as retired |
| `LEDGERFLOW_LLM_LOCATION` | Default `global` |
| `LEDGERFLOW_LLM` | `0` turns Gemini off (parser only) |

The account needs access to Cloud Vision and Vertex AI (`roles/aiplatform.user`).

- Serve it over HTTPS or on a private network: the secret and the invoices travel in each request.
- The caller waits up to 900 s for a reading. Set the platform's request timeout to at least that
  (Cloud Run defaults to 300 s).
- The request body must fit the largest upload (25 MB by default) plus multipart overhead.

### Server containers

```bash
docker build -f server/Dockerfile -t ledgerflow-server .
```

Run the image as is for the API. For the worker, override the command with `python -m app.worker`;
for the sweep, with `python -m app.requeue_stale`. The image does not run migrations.

## Deployment order

1. Create the R2 bucket and the queue Redis.
2. Apply the migration.
3. Deploy the OCR service and check `/healthz`.
4. Deploy the worker.
5. Schedule the sweep.
6. Deploy the API.
7. Release the client that handles `202` and polls (together with step 6).

## Health checks

| Piece | Check | What it does **not** prove |
|---|---|---|
| OCR service | `GET /healthz` returns `200 {"status":"ok"}` (no secret needed) | Google credentials, quota or the model |
| API | `GET /api/health` returns `200` (the API has no `/healthz`) | Database, Redis, R2 or the queue |
| Worker | No HTTP endpoint. Supervise the process and watch the queue | |
| Sweep | Exit code, and its `re-enqueued N stale extraction(s)` log line | |

Queue depth, workers and failed jobs, using the `rq` command-line tool:

```bash
rq info --url "$QUEUE_REDIS_URL"
```

A smoke test after any deploy: upload one invoice and poll `GET /api/v1/documents/{id}` until it is
`extracted`.

## Retries, failures and recovery

```text
queued ──claim──▶ processing ──success──▶ extracted
  ▲                   │      └─ same invoice already held ──▶ rejected_duplicate
  └── attempt failed ─┤ (retries left)
                      └── last attempt, or unreadable GSTR-2A ──▶ failed

failed / rejected_duplicate / stale queued·processing ──POST /requeue──▶ queued
```

- **Budget:** 1 try and 3 retries. RQ waits 10 s, 60 s and 300 s. Inline retries at once. The count
  is stored in `documents.extraction_attempts`, so it survives a worker crash.
- **What counts:** any error while reading, including an OCR timeout, a non-200 answer or a storage
  error. An unreadable GSTR-2A workbook fails on the first try.
- **Failed document:** status `failed`, with a user-safe message in its reading
  (`EXTRACTION_FAILED`, `GSTR2A_PARSE_FAILED` or `GSTR2A_NO_ROWS`). Details are only in the log.
- **Dead-letter:** after the last attempt RQ keeps the job in the `extraction` queue's
  `FailedJobRegistry` for 14 days. An unreadable GSTR-2A is not an RQ failure. Inline keeps none.
- **Remedy for `failed`:** fix the cause, then re-queue it from the inbox
  (`POST /api/v1/documents/{id}/requeue`: fresh retry budget, old reading cleared), or upload the file
  again (a failed document does not count as a duplicate). `rq requeue` does nothing here, because a
  job only claims a `queued` document.
- **`rejected_duplicate`** is not a failure: the company already holds that invoice. A misread
  invoice number is corrected with Fix & re-check (a reviewed-reading save), not by re-reading. See
  [the inbox](../accounting-engine.md#documents-inbox).
- **Discarded mid-read:** a document discarded while `processing` is never written to; the job logs
  INFO `document … was discarded while being read` and exits without a retry.
- **Redelivery is safe:** only a `queued` document can be claimed, and a result is saved only by the
  attempt that still holds the claim.

### Stale documents

The sweep takes documents that have been `queued` or `processing` and unchanged for **30 minutes**.
This covers a crashed worker, a job lost by Redis, and an enqueue that failed after the upload was
committed (the upload still answers `202`). If attempts remain, it sets the document to `queued` and
enqueues it again; otherwise it marks it `failed`. A document merely waiting in a long backlog may be
enqueued twice, which is harmless. Without the sweep, such documents stay stuck.

A user can also re-queue a stale document from the inbox: list and detail rows carry `stale: true`
under the **same** 30-minute rule (one SQL predicate shared with the sweep). Unlike a `failed`
re-queue it keeps the attempt count, so the abandoned job's late result is dropped. Before 30 minutes
the API answers `409` `code: "still_processing"` with `retry_after_seconds`.

### What to alert on

| Signal | Likely cause |
|---|---|
| Log `extraction attempt N/4 failed for document …` repeating | OCR service, Google quota or storage trouble |
| Log `an after-commit callback failed` (API) | The queue Redis was unreachable at upload time |
| Log `could not re-run extraction of document …` (sweep) | Queue unreachable; with `inline`, the reading failed |
| Log `was taken over; attempt N result dropped` | A job outlived the 30-minute limit, or a user re-queued it as stale |
| Log `was discarded while being read` (INFO) | A user discarded the document mid-read; expected, no action |
| `rq info`: queue depth growing, or no workers | Too few workers, or they are down |
| `rq info`: failed jobs rising | Documents are exhausting their retries |
| The sweep has not run or exits non-zero | Lost jobs are no longer recovered |

Nothing in the application sends alerts; connect these to the platform's monitoring.

To count documents by status, remember that row-level security applies. A role without `BYPASSRLS`
sees no rows until a tenant is set. Run this read-only, per company:

```sql
BEGIN READ ONLY;
SELECT set_config('app.current_org_id', '<org-uuid>', true),
       set_config('app.current_company_id', '<company-uuid>', true);
SELECT status, count(*), min(updated_at) FROM documents GROUP BY status;
ROLLBACK;
```

## Apply the migration to production

The head of this branch is now `b3f7a9d21c84`. Production may need all three of:

| Revision | Plan | Change |
|---|---|---|
| `e5d2a9c14f73` | 0007 | `documents.status` also allows `queued` and `processing`; new column `documents.extraction_attempts` |
| `a8c4e1f6b250` | 0008 | `documents.status` also allows `rejected_duplicate`; nullable `documents.party_gstin` / `invoice_number` (not backfilled) + an index on (company_id, party_gstin, invoice_number) |
| `b3f7a9d21c84` | 0008 | Nullable `documents.discarded_at` (soft discard) |

All are additive, so the previous code keeps working on the migrated schema. Apply them **before**
deploying the new code. Each takes a brief exclusive lock on `documents`.

> **Danger.** A bare `alembic downgrade base` run against the production database has already wiped
> its data once.
>
> - Alembic takes its URL from `DATABASE_URL`. If that variable is **unset or empty**, it falls back
>   to the application settings, which read `.env`. In this repo's setup, `.env` points at
>   **production**. A bare `alembic` command can therefore hit production.
> - Alembic ignores `TEST_DATABASE_URL`.
> - Pass an explicit `DATABASE_URL` on **every** alembic command, local ones included.
> - Against production, run **only** `current`, `heads`, `history` and `upgrade`. **Never run
>   `downgrade`.** Never run `stamp`.
> - Never point the test suite at production: it downgrades its database to `base`.

Run everything from the repo root, from the commit you are deploying.

**1. Rehearse on a throwaway local database.**

```bash
DATABASE_URL=postgresql+psycopg://ledgerapp:ledgerapp@localhost:5544/ledgerflow_test alembic -c server/alembic.ini upgrade head
```

```bash
DATABASE_URL=postgresql+psycopg://ledgerapp:ledgerapp@localhost:5544/ledgerflow_test alembic -c server/alembic.ini check
```

**2. Load the production URL for this shell only.** Typing it at the prompt keeps it out of shell
history. Use a direct or session-mode connection, not a transaction pooler.

```bash
read -rs PROD_DATABASE_URL
```

**3. Confirm the target and its current revision** (both are read-only). Check that the host printed
is the one you mean.

```bash
printf '%s\n' "$PROD_DATABASE_URL" | sed -E 's#.*@##'
```

```bash
DATABASE_URL="${PROD_DATABASE_URL:?not set}" alembic -c server/alembic.ini current
```

Keep the `${…:?}` guard on every production command: it stops the command if the variable is empty,
which would otherwise fall back to `.env`.

**4. Back up first.** `pg_dump` takes a plain `postgresql://` URL, without `+psycopg`.

```bash
pg_dump "$(printf '%s' "${PROD_DATABASE_URL:?not set}" | sed 's/^postgresql+psycopg:/postgresql:/')" --format=custom --schema=public --file="ledgerflow-prod-$(date +%Y%m%d-%H%M).dump"
```

- The dump must be taken by a role that bypasses row-level security. Otherwise `pg_dump` fails with a
  row-security error. **Do not** work around it with `--enable-row-security`: that writes a dump
  with tenant rows silently missing.
- Check that the command succeeded, then list the archive with `pg_restore --list <file>`. Best of
  all, restore it into a scratch local database and compare row counts.
- The file holds customer financial data. Keep it out of the repo and protect it. A provider backup
  or point-in-time restore is a good addition.

**5. Preview the SQL.** Replace `<current>` with the revision from step 3. This writes SQL and changes
nothing. Name the target revision; `<current>:head` fails for some starting points.

```bash
DATABASE_URL="${PROD_DATABASE_URL:?not set}" alembic -c server/alembic.ini upgrade <current>:b3f7a9d21c84 --sql
```

The preview must show only the revisions in the table above that production lacks. If it shows
**more**, production is behind by other revisions too. Stop and review each one before continuing.

**6. Upgrade. `upgrade head` only.**

```bash
DATABASE_URL="${PROD_DATABASE_URL:?not set}" alembic -c server/alembic.ini upgrade head
```

**7. Verify, then clear the variable.** `current` must show `b3f7a9d21c84 (head)`.

```bash
DATABASE_URL="${PROD_DATABASE_URL:?not set}" alembic -c server/alembic.ini current
```

```bash
unset PROD_DATABASE_URL
```

**If something goes wrong:** the upgrade runs in a transaction, so a failed upgrade leaves the schema
as it was. If the new code misbehaves, **redeploy the old code and leave the schema in place**. Let
`queued` and `processing` documents finish first: the old code does not know those states (nor
`rejected_duplicate`, nor the discard flag: pre-0008 code would show discarded documents again). Fix schema
problems with a new forward migration, or restore the backup. Do not downgrade.

## Staging checklist (pending host choice)

Run this on the chosen host with `storage_backend: r2`, `ocr_mode: http` and `queue: redis`, using
staging resources only.

1. `/healthz` on the OCR service and `/api/health` on the API return `200`. An OCR `/extract` call
   without the secret gets `401`.
2. Upload an invoice: `202`, `queued`, then `processing`, then `extracted` with a sensible reading.
   Check both an in-state and an out-of-state supplier for the right GST split.
3. The object exists in R2 under `org/…/company/…/`, and is not publicly reachable.
4. Writing the same R2 key twice is refused. The adapter relies on a conditional put to never
   overwrite; this has been tested only against a fake.
5. Upload the same file again: the existing document comes back, and no new job is queued.
6. Stop the OCR service and upload: retries after about 10, 60 and 300 s, then `failed`, with one
   job in the failed registry. Restart it and upload again: `extracted`.
7. Kill the worker in the middle of a job. After 30 minutes the sweep re-queues the document.
8. Stop the worker with `SIGTERM`: it finishes the current job and exits.
9. Import a GSTR-2A workbook and see it reach `extracted`.

## Not yet verified

- The staging end-to-end run of `redis` + `http` + `r2`. The deploy host is not chosen.
- The real `rq` library and a real queue Redis. Tests use a stand-in module.
- Real Cloudflare R2, including the never-overwrite conditional put. Tests use an in-memory fake.
- Building the OCR service image, and running the service against real Vision and Gemini.
- The commands in this runbook against any hosted environment, including the production migration
  and backup steps.
