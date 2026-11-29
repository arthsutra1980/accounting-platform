# Module 6 ERD — Core Accounting Engine

The design schema map for the [accounting engine](../accounting-engine.md). Decisions:
[ADR-0020](../decisions/0020-ledger-model.md) ·
[ADR-0021](../decisions/0021-decimal-rounding.md) ·
[ADR-0022](../decisions/0022-object-storage.md) ·
[ADR-0025](../decisions/0025-engine-semantics.md).

This is the **design** diagram, copied unchanged. Where the migrated schema differs, see
[Differences from the migrated schema](#differences-from-the-migrated-schema). The Alembic
migrations and `server/app/adapters/persistence/models.py` are authoritative.

```mermaid
%% LedgerFlow v2 — Core Accounting Engine (Module 6) ERD
%% Canonical schema map for plan 0003. Decisions: ADR-0020 (two-tier immutable ledger),
%% ADR-0021 (decimal/rounding), ADR-0022 (storage), ADR-0025 (numbering/idempotency/
%% reversal/period-lock/bill-wise/cost-centre). Identity plane = exists today (ADR-0016/17).
%% Net-new for Module 6 = everything below DOCUMENTS.
%% PARTIES = separate identity table (user decision 2026-11-28); a party links to its AR/AP
%% control LEDGER. Tax is modelled as its OWN voucher/ledger lines against tax-head ledgers
%% (Input/Output CGST/SGST/IGST, Round Off) — NOT as columns on a goods line (matches existing
%% classify() journal[]). Deferred (NOT built here): COST_CENTRES master, STOCK_ITEMS/UNITS +
%% per-line HSN/qty item detail (own voucher_item_lines table later), GST/bank/recon.
erDiagram
    ORGANIZATIONS ||--o{ COMPANIES : owns
    COMPANIES ||--o{ MEMBERSHIPS : "grants access"
    USERS ||--o{ MEMBERSHIPS : holds
    COMPANIES ||--o{ DOCUMENTS : owns
    COMPANIES ||--o{ AUDIT_LOGS : records

    COMPANIES ||--o{ FINANCIAL_YEARS : has
    FINANCIAL_YEARS ||--o{ FINANCIAL_PERIODS : "divided into (monthly)"
    COMPANIES ||--o{ ACCOUNT_GROUPS : defines
    ACCOUNT_GROUPS ||--o{ ACCOUNT_GROUPS : parent_of
    ACCOUNT_GROUPS ||--o{ LEDGERS : groups
    COMPANIES ||--o{ LEDGERS : owns
    COMPANIES ||--o{ PARTIES : has
    PARTIES ||--o| LEDGERS : "control ledger (AR/AP sub-ledger)"
    COMPANIES ||--o{ VOUCHER_TYPES : defines
    VOUCHER_TYPES ||--o{ VOUCHER_NUMBER_SEQUENCES : numbers
    FINANCIAL_YEARS ||--o{ VOUCHER_NUMBER_SEQUENCES : scopes

    COMPANIES ||--o{ VOUCHERS : contains
    FINANCIAL_YEARS ||--o{ VOUCHERS : "in FY"
    VOUCHER_TYPES ||--o{ VOUCHERS : classifies
    DOCUMENTS ||--o{ VOUCHERS : "source of (extraction)"
    USERS ||--o{ VOUCHERS : "created / posted"
    VOUCHERS ||--o| VOUCHERS : "cancels / reverses (self-ref)"

    VOUCHERS ||--o{ VOUCHER_LINES : "drafted as (mutable)"
    VOUCHERS ||--o{ LEDGER_ENTRIES : "posts to (immutable)"
    LEDGERS ||--o{ VOUCHER_LINES : "Dr / Cr"
    LEDGERS ||--o{ LEDGER_ENTRIES : "Dr / Cr"
    FINANCIAL_PERIODS ||--o{ LEDGER_ENTRIES : "dated in"
    COST_CENTRES ||..o{ VOUCHER_LINES : "tags (seam, deferred)"
    COST_CENTRES ||..o{ LEDGER_ENTRIES : "tags (seam, deferred)"

    COMPANIES {
        uuid id PK
        uuid org_id FK
        string legal_name
        string gstin
        string state_code "place-of-supply basis"
        string pan
        date fy_start
    }
    FINANCIAL_YEARS {
        uuid id PK
        uuid company_id FK
        date start_date
        date end_date
        string status "open | closed | locked"
        string label "e.g. 2026-27"
    }
    FINANCIAL_PERIODS {
        uuid id PK
        uuid company_id FK
        uuid fy_id FK
        int month "1-12 of FY"
        string status "open | locked"
        uuid locked_by FK "nullable"
        timestamptz locked_at
    }
    ACCOUNT_GROUPS {
        uuid id PK
        uuid company_id FK
        uuid parent_id FK "nullable (tree)"
        string name
        string nature "asset|liability|income|expense|equity"
        bool is_system "seeded CoA"
    }
    LEDGERS {
        uuid id PK
        uuid company_id FK
        uuid account_group_id FK
        uuid party_id FK "nullable -> PARTIES (AR/AP sub-ledger); identity lives on PARTIES"
        string name
        string code "nullable"
        bool is_system
    }
    PARTIES {
        uuid id PK
        uuid company_id FK
        string name
        string party_type "customer | supplier | both"
        string gstin "nullable"
        string state_code
        string pan "nullable"
        string address "nullable"
        string pincode "nullable"
        string registration_type "Regular|Composition|Unregistered/Consumer"
    }
    VOUCHER_TYPES {
        uuid id PK
        uuid company_id FK
        string name
        string code
        string nature "sales|purchase|payment|receipt|journal|contra|opening_balance"
        string number_prefix
        int number_width
        bool is_system
    }
    VOUCHER_NUMBER_SEQUENCES {
        uuid id PK
        uuid company_id FK
        uuid voucher_type_id FK
        uuid fy_id FK
        int last_number "incremented under SELECT FOR UPDATE at POST"
        string prefix
        int width
    }
    DOCUMENTS {
        uuid id PK
        uuid org_id FK
        uuid company_id FK
        string filename
        string storage_ref "BlobStorage key (ADR-0022)"
        string content_sha256
        bigint byte_size
        string content_type
        string kind
        jsonb extraction_json "pre-classify reading"
        string status
        uuid created_by FK
    }
    VOUCHERS {
        uuid id PK
        uuid org_id FK
        uuid company_id FK
        uuid fy_id FK
        uuid voucher_type_id FK
        string number "NULL until POST; gapless per type x FY"
        date date
        string status "draft|posted|cancelled|reversed"
        string narration
        string source "manual | extraction"
        uuid source_document_id FK "nullable; UNIQUE(company,source,source_document_id,type)"
        uuid cancelled_by_voucher_id FK "nullable (self)"
        uuid reverses_voucher_id FK "nullable (self)"
        uuid reversal_voucher_id FK "nullable (self)"
        uuid created_by FK
        uuid posted_by FK "nullable"
        timestamptz posted_at "nullable"
        timestamptz created_at
    }
    VOUCHER_LINES {
        uuid id PK
        uuid voucher_id FK
        uuid ledger_id FK "tax = its own line vs Input/Output CGST/SGST/IGST; Round Off is a line"
        int line_no
        numeric debit "18,2 (exactly one of Dr/Cr != 0)"
        numeric credit "18,2"
        string narration
        string bill_ref "nullable (bill-wise, ADR-0025 #7)"
        string bill_type "new|against|advance|on_account"
        uuid cost_centre_id FK "nullable seam (ADR-0025 #8)"
    }
    LEDGER_ENTRIES {
        uuid id PK
        uuid org_id FK
        uuid company_id FK
        uuid fy_id FK
        uuid voucher_id FK
        uuid ledger_id FK
        uuid period_id FK
        date entry_date
        numeric debit "18,2 (immutable)"
        numeric credit "18,2 (immutable)"
        string bill_ref "nullable"
        string bill_type "nullable"
        uuid cost_centre_id FK "nullable seam"
        uuid posted_by FK
        timestamptz posted_at
    }
    AUDIT_LOGS {
        uuid id PK
        uuid org_id FK
        uuid company_id FK
        uuid actor_user_id FK
        string entity_type
        uuid entity_id
        string action
        jsonb before_json
        jsonb after_json
        string reason "required for posted-voucher corrections"
        timestamptz created_at
    }
    COST_CENTRES {
        uuid id PK "DEFERRED master - column seam exists on lines/entries"
    }
    MEMBERSHIPS {
        uuid id PK
        uuid user_id FK
        uuid org_id FK
        uuid company_id FK "NULL = org-scoped role"
        string role
        string status
    }
```

## Differences from the migrated schema

| In the diagram | In the database |
|---|---|
| `org_id` shown on only some tables | All 11 engine tables carry both `org_id` and `company_id`, including `voucher_lines`, so one row-level security policy covers them all. |
| `LEDGER_ENTRIES` columns | Also has `line_no` (`UNIQUE(voucher_id, line_no)`: one posted journal per voucher) and `narration`. |
| `LEDGER_ENTRIES.period_id` | A foreign key to `financial_periods`; the column is nullable, and posting always sets it. |
| `cost_centre_id` "FK" and `COST_CENTRES` | A plain nullable column. There is no `cost_centres` table and no foreign key. |
| `DOCUMENTS` storage columns | Built (plan 0005, [ADR-0022](../decisions/0022-object-storage.md)): `storage_ref` holds `scheme:key`; all four are `NULL` on older rows. `(company_id, content_sha256)` is indexed, not unique. |
| `DOCUMENTS.extraction_json` "pre-classify reading" | The **classified** reading, replaced by the reviewed one when saved, with `schema_version` and `classifier_version`. |
| `VOUCHERS` source key | Also has `source_item_key` (the invoice's position in the reading). The unique key is `(company_id, source, source_document_id, source_item_key, voucher_type_id)`. |
| `VOUCHERS.reverses_voucher_id` | Also has a partial unique index: one reversal per original. |
| Row-level security | `documents` is under forced row-level security too, like the 11 engine tables. |
| Timestamps | Most tables also have `created_at` / `updated_at`. `audit_logs` has `created_at` only. |
