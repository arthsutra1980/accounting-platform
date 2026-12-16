# Runbook: `cleanup_originals` (stored-original retention)

Built in plan 0021 (ADR-0043). Code: `server/app/cleanup_originals.py` (CLI) and
`server/app/services/original_cleanup.py` (logic).

## What it does

This job enforces the retention policy. It is a command that runs once and exits. It is not a web
service and opens no port. Each run:

1. **Takes a lock.** It takes a Postgres advisory lock, so only one run works at a time. If another
   run holds the lock, it exits 0 and does nothing.
2. **Stamps dates.** Going company by company, it gives each document that has no `retain_until`
   one:

   | Document | Kept until |
   |---|---|
   | Has a voucher (posted to the books) | FY end + the company's retention (8, 10 or 12 years; 8 by default) |
   | Discarded, failed or rejected as a duplicate | 30 days after that happened |
   | Anything still in the inbox | No date: never deleted |

   A newly stamped date is never earlier than 30 days after the run.
3. **Deletes due files.** For each document whose `retain_until` has passed, it first re-checks the
   rule against current data. It then deletes the file from R2, marks the document's original as
   deleted and writes one audit row. The document row, its OCR reading and its vouchers are kept.
4. **Prints one summary line**, for example:
   `cleanup_originals: companies=12 stamped=340 deleted=5 skipped=0 failed=0 bytes_freed=1834221`

**Exit codes:** `1` if any delete failed, so the scheduler shows red. Otherwise `0`, which includes
a run that found the lock held. Running it twice in a row is safe.

**`skipped`** counts documents the run left alone on purpose: the rule changed since they were
listed, or the file was stored by another storage backend (a `local:` file seen by an R2 run, or the
reverse). Those can't be reached from here, so they don't count as failures. To see whether prod has
any, run `SELECT split_part(storage_ref, ':', 1), count(*) FROM documents GROUP BY 1;`.

R2's own lifecycle rules are not used, because they can only count from the upload date.

### Flags

| Flag | Effect |
|---|---|
| `--dry-run` | Changes nothing. Prints what a real run would stamp and delete. |
| `--stamp-only` | Runs only step 2. Use this once as the backfill after the migration. |
| `--as-of YYYY-MM-DD` | Acts as if today were that date (the default is today in IST). Useful with `--dry-run`. |
| `--batch N` | Documents per commit (default 200). |
| `--max N` | Stops after the delete pass has examined N documents (default 50000). |

## Deploy on Railway

### 1. Migrate prod and backfill (once)

1. Migrate prod to `e5a9c3d7b1f2` the usual way.
2. Run the backfill once, for example from a one-off Railway shell on the api service. It only
   stamps dates and deletes nothing:

   ```bash
   python -m app.cleanup_originals --stamp-only
   ```

### 2. Add the cron service

| Setting | Value |
|---|---|
| Source | Same repo, Dockerfile and root directory as the api service |
| Start command | `python -m app.cleanup_originals --dry-run` for the first week, then `python -m app.cleanup_originals` |
| Cron schedule | `30 21 * * *`. Railway reads it in UTC, so this is 03:00 IST. |
| Variables | Reference the api's variables. At least these: `DATABASE_URL`, `STORAGE_BACKEND=r2`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, and `R2_ACCOUNT_ID` (or `R2_ENDPOINT`) |
| Port, domain, volume | None |

### 3. During the dry-run week

Read the summary line in each run's logs. If `would delete=` stays at 0 or a small number that makes
sense, switch the start command to the real run.

**Related, but not part of this job:** the original viewer needs a CORS rule on the R2 bucket that
allows `GET` from the client's origin (plan 0021, step OPS1).

## Run locally

Run it from the repo root (`Codebase/v2-backend`), using the same `PYTHONPATH` as `make dev`.

> ⚠️ The repo `.env` sets `DATABASE_URL` to **prod**. Always pass a local `DATABASE_URL` explicitly,
> as in the commands below.

1. Start the local Postgres:

   ```bash
   docker compose up -d postgres
   ```

2. Migrate the local database:

   ```bash
   cd server && DATABASE_URL=postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow alembic upgrade head && cd ..
   ```

3. See what a run would do. This is safe because it changes nothing:

   ```bash
   DATABASE_URL=postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow PYTHONPATH=.:server:services/ocr python -m app.cleanup_originals --dry-run
   ```

4. Pretend it's a later date, for example to see what 30-day junk would be deleted:

   ```bash
   DATABASE_URL=postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow PYTHONPATH=.:server:services/ocr python -m app.cleanup_originals --dry-run --as-of 2027-03-01
   ```

Drop `--dry-run` to really stamp and delete.

With the default `STORAGE_BACKEND=local`, it deletes files under `~/.ledgerflow/blobs`. To test
against R2, set the `STORAGE_BACKEND` and `R2_*` variables to a **dev** bucket. Never point a local
run at the prod bucket.

## Tests

```bash
DATABASE_URL=postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow pytest server/tests/test_original_cleanup.py server/tests/test_document_retention.py -q
```
