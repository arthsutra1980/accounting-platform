"""GST purchase reconciliation: saved runs, portal rows, results, actions
(plan 0018 D1, contract D-C1, ADR-0039)

Four new tenant tables, each with its own ``org_id`` + ``company_id`` and RLS
ENABLE + FORCE + the tenant policy (conventions.md "Append-only tables"):

* ``gst_recon_runs`` — one per upload: period key + dates, source kind
  (``gstr2a`` | ``gstr2b``), the uploaded file (blob ref + sha256), the matching
  config, status, counts, who/when.
* ``gst_recon_portal_rows`` — the parsed portal documents of a run.
* ``gst_recon_results`` — one row per pairing (portal row ↔ voucher) or orphan,
  with outcome, match kind, per-head diffs and flags.
* ``gst_recon_actions`` — the user's actions on a result (accept / reject /
  resolve / ignore / link); a result's state is its latest action.

All four are written once and never changed: a ``BEFORE UPDATE OR DELETE``
trigger raises on each (the app connects as the table owner, so grants would
not bind it). A new upload is a new run; runs are never edited or deleted.

Inside the run, rows reference each other through composite FKs
``(company_id, …)`` so a row can never point into another company's run.
``voucher_id`` columns reference ``vouchers.id`` (RESTRICT); the service only
ever takes them from the company's own RLS-scoped books.

Downgrade drops the tables, triggers and function. Run Alembic only with an
explicit local DATABASE_URL.

Revision ID: b7d4e2a9c6f1
Revises: f2c8a4d6e1b9
Create Date: 2026-12-10 14:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'b7d4e2a9c6f1'
down_revision: Union[str, None] = 'f2c8a4d6e1b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TENANT_PREDICATE = (
    "org_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid "
    "AND company_id = NULLIF(current_setting('app.current_company_id', true), '')::uuid")

TABLES = ('gst_recon_runs', 'gst_recon_portal_rows', 'gst_recon_results',
          'gst_recon_actions')


def _tenant_cols():
    return [
        sa.Column('org_id', sa.UUID(), sa.ForeignKey(
            'organizations.id', ondelete='CASCADE'), nullable=False,
            index=True),
        sa.Column('company_id', sa.UUID(), sa.ForeignKey(
            'companies.id', ondelete='CASCADE'), nullable=False, index=True),
    ]


def _id():
    return sa.Column('id', sa.UUID(),
                     server_default=sa.text('gen_random_uuid()'),
                     nullable=False)


def _jsonb(name: str, default: str):
    return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()),
                     server_default=sa.text(f"'{default}'::jsonb"),
                     nullable=False)


def upgrade() -> None:
    op.create_table(
        'gst_recon_runs',
        _id(),
        *_tenant_cols(),
        sa.Column('period', sa.String(16), nullable=False),
        sa.Column('period_from', sa.Date(), nullable=False),
        sa.Column('period_to', sa.Date(), nullable=False),
        sa.Column('source_kind', sa.String(8), nullable=False),
        sa.Column('file_name', sa.String(512), nullable=False),
        sa.Column('file_ref', sa.String(1024), nullable=False),
        sa.Column('file_sha256', sa.String(64), nullable=False),
        _jsonb('config', '{}'),
        sa.Column('status', sa.String(8), nullable=False),
        sa.Column('error', sa.Text(), nullable=True),
        _jsonb('counts', '{}'),
        sa.Column('created_by', sa.UUID(), sa.ForeignKey('users.id'),
                  nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True),
                  server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_gst_recon_runs'),
        sa.UniqueConstraint('company_id', 'id',
                            name='uq_gst_recon_runs_company_id_id'),
        sa.CheckConstraint("source_kind IN ('gstr2a', 'gstr2b')",
                           name='ck_gst_recon_runs_source_kind'),
        sa.CheckConstraint("status IN ('ready', 'failed')",
                           name='ck_gst_recon_runs_status'),
        sa.CheckConstraint('period_from <= period_to',
                           name='ck_gst_recon_runs_period_range'),
    )
    op.create_index('ix_gst_recon_runs_company_period', 'gst_recon_runs',
                    ['company_id', 'period', 'created_at'])

    op.create_table(
        'gst_recon_portal_rows',
        _id(),
        *_tenant_cols(),
        sa.Column('run_id', sa.UUID(), nullable=False),
        sa.Column('row_no', sa.Integer(), nullable=False),
        sa.Column('sheet', sa.String(64), nullable=True),
        sa.Column('doc_type', sa.String(12), nullable=False),
        sa.Column('supplier_gstin', sa.String(32), nullable=False),
        sa.Column('supplier_name', sa.String(256), nullable=True),
        sa.Column('doc_no', sa.String(64), nullable=False),
        sa.Column('doc_no_norm', sa.String(64), nullable=False),
        sa.Column('doc_date', sa.Date(), nullable=True),
        sa.Column('doc_value', sa.Numeric(18, 2), nullable=True),
        sa.Column('place_of_supply', sa.String(2), nullable=True),
        sa.Column('reverse_charge', sa.Boolean(),
                  server_default=sa.text('false'), nullable=False),
        _jsonb('lines', '[]'),
        sa.Column('itc_available', sa.Boolean(), nullable=True),
        sa.Column('itc_reason', sa.Text(), nullable=True),
        sa.Column('filing_period', sa.String(16), nullable=True),
        sa.Column('filing_date', sa.Date(), nullable=True),
        _jsonb('flags', '[]'),
        sa.PrimaryKeyConstraint('id', name='pk_gst_recon_portal_rows'),
        sa.UniqueConstraint('company_id', 'id',
                            name='uq_gst_recon_portal_rows_company_id_id'),
        sa.UniqueConstraint('run_id', 'row_no',
                            name='uq_gst_recon_portal_rows_run_row_no'),
        sa.ForeignKeyConstraint(
            ['company_id', 'run_id'],
            ['gst_recon_runs.company_id', 'gst_recon_runs.id'],
            name='fk_gst_recon_portal_rows_company_run', ondelete='RESTRICT'),
        sa.CheckConstraint(
            "doc_type IN ('invoice', 'credit_note', 'debit_note')",
            name='ck_gst_recon_portal_rows_doc_type'),
    )
    op.create_index('ix_gst_recon_portal_rows_company_run',
                    'gst_recon_portal_rows', ['company_id', 'run_id'])

    op.create_table(
        'gst_recon_results',
        _id(),
        *_tenant_cols(),
        sa.Column('run_id', sa.UUID(), nullable=False),
        sa.Column('portal_row_id', sa.UUID(), nullable=True),
        sa.Column('voucher_id', sa.UUID(), sa.ForeignKey(
            'vouchers.id', ondelete='RESTRICT'), nullable=True, index=True),
        sa.Column('outcome', sa.String(20), nullable=False),
        sa.Column('match_kind', sa.String(12), nullable=True),
        _jsonb('diffs', '{}'),
        _jsonb('flags', '[]'),
        sa.PrimaryKeyConstraint('id', name='pk_gst_recon_results'),
        sa.UniqueConstraint('company_id', 'id',
                            name='uq_gst_recon_results_company_id_id'),
        sa.ForeignKeyConstraint(
            ['company_id', 'run_id'],
            ['gst_recon_runs.company_id', 'gst_recon_runs.id'],
            name='fk_gst_recon_results_company_run', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(
            ['company_id', 'portal_row_id'],
            ['gst_recon_portal_rows.company_id', 'gst_recon_portal_rows.id'],
            name='fk_gst_recon_results_company_portal_row',
            ondelete='RESTRICT'),
        sa.CheckConstraint(
            "outcome IN ('matched', 'amount_mismatch', 'missing_in_portal', "
            "'missing_in_books', 'suggested')",
            name='ck_gst_recon_results_outcome'),
        sa.CheckConstraint(
            "match_kind IS NULL OR match_kind IN "
            "('exact', 'normalised', 'suggested')",
            name='ck_gst_recon_results_match_kind'),
        sa.CheckConstraint(
            'portal_row_id IS NOT NULL OR voucher_id IS NOT NULL',
            name='ck_gst_recon_results_has_side'),
    )
    op.create_index('ix_gst_recon_results_company_run', 'gst_recon_results',
                    ['company_id', 'run_id'])

    op.create_table(
        'gst_recon_actions',
        _id(),
        *_tenant_cols(),
        sa.Column('run_id', sa.UUID(), nullable=False),
        sa.Column('result_id', sa.UUID(), nullable=False),
        sa.Column('action', sa.String(8), nullable=False),
        sa.Column('voucher_id', sa.UUID(), sa.ForeignKey(
            'vouchers.id', ondelete='RESTRICT'), nullable=True, index=True),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('actor', sa.UUID(), sa.ForeignKey('users.id'),
                  nullable=True),
        # clock_timestamp(): actions in one transaction still order by time
        sa.Column('at', sa.DateTime(timezone=True),
                  server_default=sa.text('clock_timestamp()'), nullable=False),
        sa.PrimaryKeyConstraint('id', name='pk_gst_recon_actions'),
        sa.ForeignKeyConstraint(
            ['company_id', 'run_id'],
            ['gst_recon_runs.company_id', 'gst_recon_runs.id'],
            name='fk_gst_recon_actions_company_run', ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(
            ['company_id', 'result_id'],
            ['gst_recon_results.company_id', 'gst_recon_results.id'],
            name='fk_gst_recon_actions_company_result', ondelete='RESTRICT'),
        sa.CheckConstraint(
            "action IN ('accept', 'reject', 'resolve', 'ignore', 'link')",
            name='ck_gst_recon_actions_action'),
        sa.CheckConstraint("action <> 'link' OR voucher_id IS NOT NULL",
                           name='ck_gst_recon_actions_link_voucher'),
    )
    op.create_index('ix_gst_recon_actions_company_run', 'gst_recon_actions',
                    ['company_id', 'run_id', 'at'])

    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {t}_tenant_isolation ON {t} FOR ALL "
            f"USING ({_TENANT_PREDICATE}) WITH CHECK ({_TENANT_PREDICATE})")

    op.execute(
        "CREATE OR REPLACE FUNCTION gst_recon_immutable() "
        "RETURNS trigger AS $$ "
        "BEGIN "
        "  RAISE EXCEPTION '% is append-only and immutable (plan 0018 D); % "
        "is not allowed. A new upload is a new run; a result changes only by "
        "a new action.', TG_TABLE_NAME, TG_OP; "
        "END; "
        "$$ LANGUAGE plpgsql")
    for t in TABLES:
        op.execute(
            f"CREATE TRIGGER trg_{t}_immutable "
            f"BEFORE UPDATE OR DELETE ON {t} "
            f"FOR EACH ROW EXECUTE FUNCTION gst_recon_immutable()")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TRIGGER IF EXISTS trg_{t}_immutable ON {t}")
    op.execute("DROP FUNCTION IF EXISTS gst_recon_immutable()")
    for t in reversed(TABLES):
        op.drop_table(t)
