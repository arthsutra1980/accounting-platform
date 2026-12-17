"""Per-company storage limits (plan 0023 AC8, ADR-0046).

Usage is the bytes of the originals a company still keeps. The limit is never a
number in code or config: a platform admin edits the default and each company's
override, and ``effective_limit`` is the one place that turns them into a limit.
Enforcement, ``/company/storage`` and the admin screen all go through it.
ORM-free (P3).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple

from app.ports import dto
from app.ports.company_repo import CompanyRepo
from app.ports.document_repo import DocumentRepo
from app.ports.platform_audit_repo import PlatformAuditRepo
from app.ports.platform_settings_repo import PlatformSettingsRepo
from app.services import suspension

SETTINGS_KEY = "storage"
MODES = ("default", "custom", "unlimited")
MIN_LIMIT_BYTES = 100 * 1024 * 1024         # a floor against typos, no ceiling
_BIGINT_MAX = 2 ** 63 - 1                   # what the column can hold
WARN_MIN, WARN_MAX = 50, 99
PLATFORM_TARGET = uuid.UUID(int=0)          # audit target of a setting change
_UNSEEDED_WARN_PERCENT = 80                 # what the migration seeds

LIMIT_CODE = "storage_limit_reached"


class InvalidSetting(Exception):
    """A limit, warning threshold or mode that is not allowed."""


class LimitReached(Exception):
    def __init__(self, used_bytes: int, limit_bytes: int) -> None:
        super().__init__(
            "This company has reached its storage limit "
            f"({_size(used_bytes)} of {_size(limit_bytes)}). Ask your "
            "administrator to free space or raise the limit.")
        self.used_bytes, self.limit_bytes = used_bytes, limit_bytes


@dataclass(frozen=True)
class StorageSettings:
    default_limit_bytes: Optional[int]
    warn_percent: int
    updated_at: Optional[datetime] = None
    updated_by: Optional[uuid.UUID] = None

    def value(self) -> dict:
        return {"default_limit_bytes": self.default_limit_bytes,
                "warn_percent": self.warn_percent}


def _size(n: int) -> str:
    for unit, factor in (("GB", 1024 ** 3), ("MB", 1024 ** 2)):
        if n >= factor:
            return f"{n / factor:.1f}".removesuffix(".0") + f" {unit}"
    return f"{n / 1024:.0f} KB"


def read_settings(settings: PlatformSettingsRepo) -> StorageSettings:
    """Read on every use, so a change applies to the next upload."""
    row = settings.get(SETTINGS_KEY)
    if row is None:                         # the migration seeds it
        return StorageSettings(None, _UNSEEDED_WARN_PERCENT)
    return StorageSettings(row.value.get("default_limit_bytes"),
                           row.value.get("warn_percent",
                                         _UNSEEDED_WARN_PERCENT),
                           row.updated_at, row.updated_by)


def effective_limit(company: dto.Company, settings: StorageSettings
                    ) -> Tuple[Optional[int], str]:
    """``(limit_bytes or None for no limit, where it came from)``.

    Order: the company's own ``unlimited`` or ``custom`` override, then (step 3,
    **reserved for billing, D-017/D-018**: subscription plan quota plus storage
    add-ons — plug them in here) and last the platform default. Nothing else may
    compute a limit.
    """
    if company.storage_limit_mode == "unlimited":
        return None, "company_unlimited"
    if company.storage_limit_mode == "custom":
        return company.storage_limit_bytes, "company_custom"
    # step 3: plan quota + add-ons
    if settings.default_limit_bytes is None:
        return None, "none"
    return settings.default_limit_bytes, "platform_default"


def percent(used_bytes: int, limit_bytes: Optional[int]) -> Optional[float]:
    if limit_bytes is None:
        return None
    return round(used_bytes * 100 / limit_bytes, 1)


def check_upload(docs: DocumentRepo, company: dto.Company,
                 settings: PlatformSettingsRepo, incoming_bytes: int) -> None:
    """Refuse a batch that would take the company past its limit. With a limit,
    the company's uploads take turns until this transaction ends, so two at
    once cannot both fit into the same room."""
    limit, _ = effective_limit(company, read_settings(settings))
    if limit is None:
        return
    docs.lock_storage(company.id)
    used, _ = docs.storage_usage(company.id)
    if used + incoming_bytes > limit:
        raise LimitReached(used, limit)


def company_view(company: dto.Company, settings: StorageSettings,
                 used_bytes: int) -> dict:
    """What the company itself sees."""
    limit, _ = effective_limit(company, settings)
    return {"used_bytes": used_bytes, "limit_bytes": limit,
            "percent": percent(used_bytes, limit),
            "warn_percent": settings.warn_percent}


def admin_row(company: dto.Company, settings: StorageSettings, *,
              used_bytes: int, documents_stored: int,
              retention_years: int) -> dict:
    limit, source = effective_limit(company, settings)
    return {"company_id": str(company.id), "name": company.name,
            "retention_years": retention_years, "used_bytes": used_bytes,
            "documents_stored": documents_stored,
            "limit_mode": company.storage_limit_mode,
            "limit_bytes": company.storage_limit_bytes,
            "effective_limit_bytes": limit, "limit_source": source,
            "percent": percent(used_bytes, limit)}


def _check_limit(limit_bytes: int) -> None:
    if not MIN_LIMIT_BYTES <= limit_bytes <= _BIGINT_MAX:
        raise InvalidSetting("A storage limit must be at least 100 MB.")


def update_settings(*, settings: PlatformSettingsRepo,
                    audit: PlatformAuditRepo, changes: dict,
                    reason: Optional[str],
                    actor: suspension.Actor) -> StorageSettings:
    """``changes`` holds only the fields to change; a ``default_limit_bytes``
    of None means no default limit."""
    if not changes:
        raise InvalidSetting("Nothing to change.")
    if changes.get("default_limit_bytes") is not None:
        _check_limit(changes["default_limit_bytes"])
    if "warn_percent" in changes:
        warn = changes["warn_percent"]
        if warn is None or not WARN_MIN <= warn <= WARN_MAX:
            raise InvalidSetting(f"The warning threshold must be {WARN_MIN} to "
                                 f"{WARN_MAX} percent.")
    text = suspension.required_reason(reason)
    before = read_settings(settings).value()
    settings.set(SETTINGS_KEY, {**before, **changes}, actor.user_id)
    after = read_settings(settings)
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="platform.setting", target_type="platform",
                 target_id=PLATFORM_TARGET, reason=text, before=before,
                 after=after.value())
    return after


def set_company_limit(*, companies: CompanyRepo, audit: PlatformAuditRepo,
                      company_id: uuid.UUID, mode: str,
                      limit_bytes: Optional[int], reason: Optional[str],
                      actor: suspension.Actor) -> dto.Company:
    """Lowering a limit below current usage is allowed: uploads stay blocked
    until usage drops."""
    company = companies.get(company_id)
    if company is None:
        raise suspension.TargetNotFound("Company not found")
    if mode not in MODES:
        raise InvalidSetting(f"mode must be one of {', '.join(MODES)}.")
    if mode == "custom":
        if limit_bytes is None:
            raise InvalidSetting("A custom limit needs limit_bytes.")
        _check_limit(limit_bytes)
    elif limit_bytes is not None:
        raise InvalidSetting("limit_bytes goes only with a custom limit.")
    text = suspension.required_reason(reason)
    before = {"mode": company.storage_limit_mode,
              "limit_bytes": company.storage_limit_bytes}
    done = companies.set_storage_limit(company.id, mode=mode,
                                       limit_bytes=limit_bytes)
    audit.record(actor_user_id=actor.user_id, actor_label=actor.label,
                 action="company.storage_limit", target_type="company",
                 target_id=company.id, reason=text, before=before,
                 after={"mode": mode, "limit_bytes": limit_bytes})
    return done
