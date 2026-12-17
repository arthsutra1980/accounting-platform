# LedgerFlow v2 — dev shortcuts.
# Targets fill out as migration modules land (A2–A8). Placeholders for now.

.PHONY: install dev test lint fmt admin-grant admin-revoke admin-list

install:          ## Install backend deps
	pip install -r server/requirements.txt

dev:              ## Run the server locally (OCR in-process)
	# Three source roots on the path: repo root -> `shared`, server -> `app`,
	# services/ocr -> `reading` (same scheme as pyproject's pytest pythonpath).
	PYTHONPATH="$(CURDIR):$(CURDIR)/server:$(CURDIR)/services/ocr" \
		uvicorn app.main:app --reload --port 8000

test:             ## Run tests (added during migration)
	pytest

lint:             ## Lint (ruff config added later)
	ruff check .

fmt:              ## Format
	ruff format .

# Platform admins (plan 0023). Acts on DATABASE_URL — the repo .env points at
# PROD. Each target prints the database first; grant/revoke ask to confirm.
ADMIN_CLI = PYTHONPATH="$(CURDIR):$(CURDIR)/server:$(CURDIR)/services/ocr" \
	python -m app.admin_cli

admin-grant:      ## make admin-grant EMAIL=you@example.com
	@test -n "$(EMAIL)" || { echo "usage: make admin-grant EMAIL=<email>"; exit 2; }
	@$(ADMIN_CLI) grant "$(EMAIL)"

admin-revoke:     ## make admin-revoke EMAIL=you@example.com
	@test -n "$(EMAIL)" || { echo "usage: make admin-revoke EMAIL=<email>"; exit 2; }
	@$(ADMIN_CLI) revoke "$(EMAIL)"

admin-list:       ## who is a platform admin
	@$(ADMIN_CLI) list
