"""retention of stored originals (plan 0021 BE1, ADR-0043)

* ``organizations.document_retention_years`` smallint NOT NULL DEFAULT 8,
  CHECK in (8, 10, 12) — the org default.
* ``companies.document_retention_years`` smallint NULL, same CHECK — NULL =
  follow the organization.
* ``documents.retain_until`` date NULL, ``documents.retention_class``
  varchar(8) NULL CHECK in ('books', 'short'), ``documents.original_deleted_at``
  timestamptz NULL — the stamp the nightly cleanup reads (NULL = hold).
* partial index ``ix_documents_retention_due (retain_until)`` over documents
  that still hold an original.

Schema only, no data step: ``documents`` is under RLS FORCE, so existing rows
are stamped later by the cleanup job's stamp pass (the backfill), per company.
Run Alembic only with an explicit local DATABASE_URL.

Revision ID: e5a9c3d7b1f2
Revises: d8f2b6c4a9e1
Create Date: 2026-12-15 10:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e5a9c3d7b1f2'
down_revision: Union[str, None] = 'd8f2b6c4a9e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('organizations', sa.Column(
        'document_retention_years', sa.SmallInteger(), nullable=False,
        server_default=sa.text('8')))
    op.create_check_constraint(
        op.f('ck_organizations_document_retention_years'), 'organizations',
        'document_retention_years IN (8, 10, 12)')
    op.add_column('companies', sa.Column(
        'document_retention_years', sa.SmallInteger(), nullable=True))
    op.create_check_constraint(
        op.f('ck_companies_document_retention_years'), 'companies',
        'document_retention_years IS NULL OR '
        'document_retention_years IN (8, 10, 12)')
    op.add_column('documents', sa.Column('retain_until', sa.Date(),
                                         nullable=True))
    op.add_column('documents', sa.Column('retention_class', sa.String(8),
                                         nullable=True))
    op.add_column('documents', sa.Column(
        'original_deleted_at', sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        op.f('ck_documents_retention_class_valid'), 'documents',
        "retention_class IN ('books', 'short')")
    op.create_index(
        'ix_documents_retention_due', 'documents', ['retain_until'],
        postgresql_where=sa.text('storage_ref IS NOT NULL AND '
                                 'original_deleted_at IS NULL'))


def downgrade() -> None:
    op.drop_index('ix_documents_retention_due', table_name='documents')
    op.drop_constraint(op.f('ck_documents_retention_class_valid'),
                       'documents', type_='check')
    op.drop_column('documents', 'original_deleted_at')
    op.drop_column('documents', 'retention_class')
    op.drop_column('documents', 'retain_until')
    op.drop_constraint(op.f('ck_companies_document_retention_years'),
                       'companies', type_='check')
    op.drop_column('companies', 'document_retention_years')
    op.drop_constraint(op.f('ck_organizations_document_retention_years'),
                       'organizations', type_='check')
    op.drop_column('organizations', 'document_retention_years')
