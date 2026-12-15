"""Plan 0005 D0.3 + D1.0.1 — the two migrations, on a throwaway database that
already holds rows (which is what exposes the FORCE-RLS backfill trap)."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from test_vouchers_migration import (_alembic_cfg, _rls_forced,  # noqa: F401
                                     throwaway_db_url)

_BEFORE = "f097c32ae5b1"
_D0 = "6ea972c15b30"
_D10 = "365f1e4834e2"
_D13 = "b7d41c9a2e58"
_D30 = "c3a1f5d80b27"
_ASYNC = "e5d2a9c14f73"
_DEDUPE = "a8c4e1f6b250"
_DISCARD = "b3f7a9d21c84"
_CASH_BANK = "d4e8b1c7a920"     # plan 0009 BE2 data backfill
_OPENING_DIFF = "f1a6c3d8e297"  # plan 0010 BE2 data backfill
_CAPITAL = "a2d7e4b9c013"       # plan 0010 BE10 data backfill
_MASTERS = "c7e3f1a9b2d4"       # plan 0011 BE2 case-insensitive names + GSTIN
_STOCK = "e8b4d2f6a1c3"         # plan 0012 BE1 stock core
_MAPPINGS = "b7c4e9a2d6f1"      # plan 0012b BE1 stock_item_mappings
_STOCK_GROUPS = "d2a6f8c4b1e7"  # plan 0015 B2 stock_groups
_SUNDRY = "a4c9e1f7b3d5"        # plan 0016 BE2 Sundry sub-groups backfill
_GST_SCHEMA = "c5e2a8d9f4b1"    # plan 0018 A1 voucher GST identity + lines
_GST_BACKFILL = "d7f3b6a1c8e2"  # plan 0018 A5 GST backfill (data)
_NOTES = "e9b3d5f7a2c4"         # plan 0018 B1 credit / debit notes
_GST_FREQ = "f2c8a4d6e1b9"      # plan 0018 C1 companies.gst_filing_frequency
_RECON = "b7d4e2a9c6f1"         # plan 0018 D1 GST reconciliation runs
_RCM = "c3e7a1f9d2b4"           # plan 0018 E1 reverse charge
_CESS = "d8f2b6c4a9e1"          # plan 0018 E3 cess rate


def _tenant_ids():
    return {k: uuid.uuid4()
            for k in ("org", "co", "doc", "fy", "vt", "extracted", "manual")}


def _set_tenant(conn, ids):
    for name in ("org", "company"):
        conn.execute(text("SELECT set_config(:k, :v, true)"), {
            "k": f"app.current_{name}_id",
            "v": str(ids["org" if name == "org" else "co"])})


def _seed_pre_d0_rows(engine, ids):
    with engine.begin() as c:
        c.execute(text("INSERT INTO organizations (id, name) "
                       "VALUES (:org, 'O')"), ids)
        c.execute(text("INSERT INTO companies (id, org_id, name) "
                       "VALUES (:co, :org, 'C')"), ids)
        _set_tenant(c, ids)
        c.execute(text("INSERT INTO documents (id, org_id, company_id, "
                       "filename, status) VALUES (:doc, :org, :co, 'old.pdf', "
                       "'extracted')"), ids)
        c.execute(text(
            "INSERT INTO financial_years (id, org_id, company_id, start_date, "
            "end_date, label) VALUES (:fy, :org, :co, '2026-04-01', "
            "'2027-03-31', '2026-27')"), ids)
        c.execute(text(
            "INSERT INTO voucher_types (id, org_id, company_id, name, code, "
            "nature, number_prefix, number_width, is_system) VALUES (:vt, :org, "
            ":co, 'Purchase', 'PURCHASE', 'purchase', 'P', 4, true)"), ids)
        _insert_voucher(c, ids, ids["extracted"], "extraction", ids["doc"])
        _insert_voucher(c, ids, ids["manual"], "manual", None)


def _insert_voucher(conn, ids, voucher_id, source, document_id):
    conn.execute(text(
        "INSERT INTO vouchers (id, org_id, company_id, fy_id, voucher_type_id, "
        "date, source, source_document_id) VALUES (:id, :org, :co, :fy, :vt, "
        "'2026-04-10', :source, :document_id)"),
        {**ids, "id": voucher_id, "source": source,
         "document_id": document_id})


def test_chain_is_linear_with_a_single_head():
    from alembic.script import ScriptDirectory
    scripts = ScriptDirectory.from_config(_alembic_cfg("postgresql://unused"))
    heads = scripts.get_heads()
    assert len(heads) == 1               # later plans chain on top of _CESS
    assert _CESS in {r.revision for r in scripts.walk_revisions("base", heads[0])}
    assert scripts.get_revision(_CESS).down_revision == _RCM
    assert scripts.get_revision(_RCM).down_revision == _RECON
    assert scripts.get_revision(_RECON).down_revision == _GST_FREQ
    assert scripts.get_revision(_GST_FREQ).down_revision == _NOTES
    assert scripts.get_revision(_NOTES).down_revision == _GST_BACKFILL
    assert scripts.get_revision(_GST_BACKFILL).down_revision == _GST_SCHEMA
    assert scripts.get_revision(_GST_SCHEMA).down_revision == _SUNDRY
    assert scripts.get_revision(_SUNDRY).down_revision == _STOCK_GROUPS
    assert scripts.get_revision(_STOCK_GROUPS).down_revision == _MAPPINGS
    assert scripts.get_revision(_MAPPINGS).down_revision == _STOCK
    assert scripts.get_revision(_STOCK).down_revision == _MASTERS
    assert scripts.get_revision(_MASTERS).down_revision == _CAPITAL
    assert scripts.get_revision(_CAPITAL).down_revision == _OPENING_DIFF
    assert scripts.get_revision(_OPENING_DIFF).down_revision == _CASH_BANK
    assert scripts.get_revision(_CASH_BANK).down_revision == _DISCARD
    assert scripts.get_revision(_DISCARD).down_revision == _DEDUPE
    assert scripts.get_revision(_DEDUPE).down_revision == _ASYNC
    assert scripts.get_revision(_ASYNC).down_revision == _D30
    assert scripts.get_revision(_D30).down_revision == _D13
    assert scripts.get_revision(_D13).down_revision == _D10
    assert scripts.get_revision(_D10).down_revision == _D0
    assert scripts.get_revision(_D0).down_revision == _BEFORE


def test_fresh_database_has_no_model_drift(throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    command.upgrade(cfg, "head")
    command.check(cfg)                       # raises if models != schema
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_existing_rows_survive_up_down_up(throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    ids = _tenant_ids()
    command.upgrade(cfg, _BEFORE)
    _seed_pre_d0_rows(engine, ids)

    for _ in range(2):
        command.upgrade(cfg, "head")
        for table in ("documents", "vouchers"):
            assert _rls_forced(engine, table), f"{table} lost FORCE RLS"
        with engine.begin() as c:
            # still isolated: with no tenant set, nothing is visible
            assert c.execute(text("SELECT count(*) FROM vouchers")).scalar() == 0
            _set_tenant(c, ids)
            assert c.execute(text(
                "SELECT content_sha256, byte_size, content_type, storage_ref "
                "FROM documents")).one() == (None, None, None, None)
            keys = dict(c.execute(text(
                "SELECT id, source_item_key FROM vouchers")).all())
            assert keys == {ids["extracted"]: 0, ids["manual"]: None}
        command.downgrade(cfg, _BEFORE)
        with engine.begin() as c:
            _set_tenant(c, ids)
            assert c.execute(text("SELECT count(*) FROM vouchers")).scalar() == 2
            assert c.execute(text("SELECT count(*) FROM documents")).scalar() == 1
        for table in ("documents", "vouchers"):
            assert _rls_forced(engine, table)
    engine.dispose()


def test_byte_size_cannot_be_negative(throwaway_db_url):
    from alembic import command
    engine = create_engine(throwaway_db_url)
    ids = _tenant_ids()
    command.upgrade(_alembic_cfg(throwaway_db_url), _BEFORE)
    _seed_pre_d0_rows(engine, ids)
    command.upgrade(_alembic_cfg(throwaway_db_url), "head")
    with pytest.raises(IntegrityError, match="byte_size_nonneg"):
        with engine.begin() as c:
            _set_tenant(c, ids)
            c.execute(text("UPDATE documents SET byte_size = -1"))
    engine.dispose()


def test_downgrade_maps_the_long_status_and_refuses_to_lose_vouchers(
        throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    ids = _tenant_ids()
    command.upgrade(cfg, _BEFORE)
    _seed_pre_d0_rows(engine, ids)
    command.upgrade(cfg, "head")
    with engine.begin() as c:
        _set_tenant(c, ids)
        c.execute(text("UPDATE documents SET status = 'partially_bridged'"))
    command.downgrade(cfg, _D0)
    with engine.begin() as c:
        _set_tenant(c, ids)
        assert c.execute(text("SELECT status FROM documents")).scalar() == \
            "reviewed"

    command.upgrade(cfg, "head")
    with engine.begin() as c:
        _set_tenant(c, ids)
        c.execute(text(
            "INSERT INTO vouchers (org_id, company_id, fy_id, voucher_type_id, "
            "date, source, source_document_id, source_item_key) VALUES (:org, "
            ":co, :fy, :vt, '2026-04-10', 'extraction', :doc, 1)"), ids)
    with pytest.raises(IntegrityError, match="uq_vouchers_source_document"):
        command.downgrade(cfg, _D0)
    engine.dispose()


def test_dedupe_downgrade_keeps_a_rejected_duplicate_unbridgeable(
        throwaway_db_url):
    from alembic import command
    cfg = _alembic_cfg(throwaway_db_url)
    engine = create_engine(throwaway_db_url)
    ids = _tenant_ids()
    command.upgrade(cfg, _BEFORE)
    _seed_pre_d0_rows(engine, ids)
    command.upgrade(cfg, "head")
    with engine.begin() as c:
        _set_tenant(c, ids)
        c.execute(text("UPDATE documents SET status = 'rejected_duplicate'"))
    command.downgrade(cfg, _ASYNC)
    assert _rls_forced(engine, "documents")
    with engine.begin() as c:
        _set_tenant(c, ids)
        assert c.execute(text("SELECT status FROM documents")).scalar() == \
            "failed"
    command.upgrade(cfg, "head")
    engine.dispose()
