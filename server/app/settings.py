"""Infrastructure configuration for the server — the one platform-aware seam.

Everything here is *infra*: where the datastore lives, which browser origins may
call the API, whether OCR runs in-process or over HTTP, which LLM provider to
read with, how we talk to Google OAuth / Redis / the email provider. It is read
from the environment (12-factor, P2) so the same image runs on any platform by
changing env alone — no hardcoded hosts or secrets (P1/P2).

This is additive. It does NOT touch the accounting domain's own configuration:
the accounting constants (state codes, ledger naming) still live in
``app.domain.config``; a company's identity now lives in the ``companies`` table
(ADR-0016), loaded per request from the active session rather than from a
process-global (B4).

Field -> env var is the upper-cased name (pydantic-settings, case-insensitive),
e.g. ``DATABASE_URL``, ``REDIS_URL``, ``GOOGLE_CLIENT_ID``, ``SESSION_TTL``.
"""
from __future__ import annotations

import logging
from pathlib import Path

import yaml
from pydantic_settings import (BaseSettings, PydanticBaseSettingsSource,
                               SettingsConfigDict, YamlConfigSettingsSource)

_log = logging.getLogger(__name__)

_SERVER_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = _SERVER_DIR.parent

# Non-sensitive operational config (which adapters, URLs, toggles, tunables)
# lives in a gitignored ``config.yaml`` so a config change never needs a commit;
# secrets stay in ``.env`` / real env vars. Discovery mirrors ``.env``: repo
# root then server/, with the server-dir file winning. Precedence overall:
# real env var > .env > config.yaml > the field defaults below.
_YAML_FILES = (str(_REPO_ROOT / "config.yaml"), str(_SERVER_DIR / "config.yaml"))

# Keys that must NEVER be placed in config.yaml (it is shareable); if seen there
# we warn so a secret does not leak into the operational-config file.
_SECRET_KEYS = frozenset({
    "database_url", "redis_url", "session_secret", "google_client_secret",
    "resend_api_key", "r2_account_id", "r2_access_key_id",
    "r2_secret_access_key", "r2_bucket", "r2_endpoint", "ocr_service_secret",
    "queue_redis_url", "blob_url_secret",
})

# Local default DB location (legacy SQLite). Retained only for the one-time
# port of the seeded client into organizations/companies (B1.8); no runtime path
# uses it after that. Postgres is the system-of-record (ADR-0013).
_DEFAULT_DB = _SERVER_DIR / "data" / "ledgerflow.db"


class Settings(BaseSettings):
    """Process-wide infra config, loaded once at the composition root (deps.py)."""

    # Absolute `.env` paths so discovery is independent of the working directory:
    # `make dev` runs uvicorn from the repo root, but a developer may keep `.env`
    # in the repo root or under server/. The server-dir file wins on conflict,
    # and real environment variables always override either (12-factor, P2).
    model_config = SettingsConfigDict(
        env_file=(str(_REPO_ROOT / ".env"), str(_SERVER_DIR / ".env")),
        yaml_file=_YAML_FILES,
        extra="ignore")

    @classmethod
    def settings_customise_sources(
        cls, settings_cls,
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Precedence (first wins): real env var > .env > config.yaml > defaults.
        The YAML source sits below the env/.env sources, so a value set in the
        environment always overrides config.yaml (12-factor, P2), while
        config.yaml overrides the code defaults without a commit."""
        _warn_if_secrets_in_yaml()
        return (init_settings, env_settings, dotenv_settings,
                YamlConfigSettingsSource(settings_cls), file_secret_settings)

    # --- persistence: PostgreSQL system-of-record (ADR-0013) ---------------
    # SQLAlchemy URL for the Postgres engine. `postgresql+psycopg://…` uses
    # psycopg 3. The default matches docker-compose's Postgres service; prod
    # points DATABASE_URL at the managed instance. Dev == prod engine (no SQLite).
    database_url: str = (
        "postgresql+psycopg://ledgerflow:ledgerflow@localhost:5432/ledgerflow")

    # Legacy SQLite path — retained only as documentation of the old default;
    # no runtime path uses it after B1.8. Postgres is the system-of-record.
    ledgerflow_db: str = str(_DEFAULT_DB)

    # On startup, port the legacy single client into a default org + company if
    # none exists (B1.8). Tests disable this so an empty schema stays empty.
    seed_default_org: bool = True

    # --- sessions: server-side in Redis (ADR-0015) -------------------------
    # Opaque session ids live in Redis; the cookie only carries a signed id.
    # Admin-revoke destroys the session here, so it takes effect instantly.
    redis_url: str = "redis://localhost:6379/0"
    session_ttl: int = 60 * 60 * 24 * 14          # 14 days, seconds
    # Secret that signs the opaque session-id cookie (itsdangerous). MUST be set
    # to a strong random value in any shared/prod environment.
    session_secret: str = "dev-only-insecure-session-secret-change-me"
    session_cookie_name: str = "lf_session"
    session_cookie_secure: bool = False           # True in prod (HTTPS only)
    session_cookie_samesite: str = "lax"          # Lax: survives top-level OAuth redirect
    session_cookie_domain: str = ""               # blank = host-only cookie

    # --- Google OAuth 2.0 (ADR-0015) ---------------------------------------
    google_client_id: str = ""
    google_client_secret: str = ""
    # Backend callback Google redirects to after consent (must be registered in
    # the Google console — versioned under /api/v1, ADR-0019).
    oauth_redirect_uri: str = "http://localhost:8000/api/v1/auth/callback"

    # --- transactional email (ADR-0018) ------------------------------------
    # "log" (dev/test) prints the invite and sends nothing; "resend" (prod)
    # posts to the Resend API. Dev↔prod is this one switch, no code change.
    email_provider: str = "log"                   # log | resend
    resend_api_key: str = ""
    email_from: str = "Ledgerline <onboarding@resend.dev>"

    # Public base URL of the frontend, used to build invite-accept links
    # (e.g. {APP_BASE_URL}/invite/accept?token=...).
    app_base_url: str = "http://localhost:3000"

    # --- API surface --------------------------------------------------------
    # Browser origins allowed to call the API (the Next.js client). Credentials
    # are allowed (session cookie), so this must be an explicit list, never "*".
    # Comma-separated in the env; use `cors_origin_list` to read it.
    cors_origins: str = "http://localhost:3000"

    # --- OCR extraction (ADR-0004) -----------------------------------------
    # "in_process" runs the reading pipeline inside this server (Decision:
    # in-process first). "http" calls a split-out OCR service at
    # `ocr_service_url`. Selects the InvoiceExtractor adapter in deps.py.
    ocr_mode: str = "in_process"
    ocr_service_url: str = ""
    # Secret: .env / env vars only. Must match the OCR service's own value.
    ocr_service_secret: str = ""

    # --- reading ------------------------------------------------------------
    # Which LLM reads the invoice. The reading pipeline keeps its own provider
    # env; this is forward config for the reader wiring.
    llm_provider: str = "gemini"

    # --- document originals (ADR-0022) -------------------------------------
    # "local" (default) is for dev / single-node use: see
    # adapters/storage/local_disk.py. STORAGE_DIR must be outside the web root
    # and the repo, on a durable volume if originals are to survive a redeploy.
    # "r2" is Cloudflare R2 (adapters/storage/r2.py), configured by R2_*.
    storage_backend: str = "local"
    storage_dir: str = str(Path.home() / ".ledgerflow" / "blobs")
    # Secrets: .env / env vars only. The bucket must be private.
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = ""
    r2_endpoint: str = ""       # blank = derived from r2_account_id
    # Secret: signs the short-lived links to local-disk originals (ADR-0045).
    # Blank = a key derived from session_secret.
    blob_url_secret: str = ""

    # --- background work (ADR-0023) ----------------------------------------
    # "inline" (default) runs each job inside the API process. "redis" queues it
    # with RQ for `python -m app.worker`, on a dedicated persistent TCP Redis —
    # not `redis_url`.
    queue: str = "inline"
    # Secret: .env / env vars only. Required when queue=redis.
    queue_redis_url: str = ""

    # --- upload limits (/extract) ------------------------------------------
    max_upload_file_bytes: int = 25 * 1024 * 1024
    max_upload_files: int = 50
    max_upload_request_bytes: int = 100 * 1024 * 1024
    max_xlsx_uncompressed_bytes: int = 100 * 1024 * 1024

    # --- stored image invoices (plan 0021 BE6, ADR-0044) --------------------
    # After a reading is stored, a PNG/JPEG invoice longer than this on its long
    # edge, or bigger than this many bytes, is re-encoded as a smaller JPEG.
    image_max_edge: int = 2400
    image_compress_min_bytes: int = 1_500_000

    @property
    def cors_origin_list(self) -> list[str]:
        """`cors_origins` as a list, splitting on commas and dropping blanks."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


def _warn_if_secrets_in_yaml() -> None:
    """Best-effort guard: config.yaml is for *non-sensitive* operational config.
    If a secret key is found there, warn loudly — it belongs in .env / env vars,
    not in the shareable operational file."""
    for path in _YAML_FILES:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = yaml.safe_load(fh) or {}
        except FileNotFoundError:
            continue
        except Exception as exc:  # noqa: BLE001 - never block startup on this
            _log.warning("could not read %s for the secret-key check: %s", path, exc)
            continue
        if not isinstance(data, dict):
            continue
        leaked = _SECRET_KEYS & {str(k).lower() for k in data}
        if leaked:
            _log.warning(
                "config.yaml (%s) contains secret key(s) %s — move these to .env / "
                "environment variables; config.yaml is for non-sensitive config only.",
                path, ", ".join(sorted(leaked)))
