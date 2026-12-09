"""Plan 0005 D1.2 — turning a document's reviewed reading into draft vouchers:
the per-item result contract, savepoint isolation, refusals and status."""
from __future__ import annotations

import datetime as dt
import threading
import uuid
from contextlib import contextmanager
from decimal import Decimal

import pytest
from sqlalchemy import text

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import make_session_factory, set_rls_context
from app.domain import coa
from app.domain.classify import classify
from app.domain.config import company_config_from_fields, use_company
from app.domain.validate import gstin_checksum
from app.services import extraction_bridge as eb
from app.services import masters_seed, periods
from app.services.extraction import extraction_payload
from shared.models import Invoice, LineItem
from test_accounting_api import (_balanced_draft_body, _create_fy,
                                 _journal_type, _ledgers_by_code, _new_client,
                                 _signin)
from test_documents import _upload


def _gstin(first14):
    """A GSTIN that passes validation: an invalid one is an error-severity
    exception, which makes an invoice unbridgeable."""
    return first14 + gstin_checksum(first14)


GSTIN_A = _gstin("27AAAAA0000A1Z")
GSTIN_B = _gstin("29BBBBB0000B1Z")
SELLER_GSTIN = _gstin("07AAAAA0000A1Z")
# The clashing invoice carries its own GSTIN: since plan 0011 the bridge
# matches a party by GSTIN first, so sharing SELLER_GSTIN would reuse
# "Seller One" instead of clashing.
CLASH_GSTIN = _gstin("07CCCCC0000C1Z")
THIRD_GSTIN = _gstin("07DDDDD0000D1Z")

ITEM_KEYS = {"invoice_index", "status", "voucher_id", "voucher_status",
             "error_code", "message"}
# A system ledger that is not a party's own: a party of this name cannot get a
# control ledger, and that is only discovered after the party row (and the
# invoice's nominal ledger) have been inserted.
CLASH = next(s.name for s in coa.SYSTEM_LEDGERS
             if s.code == coa.CODE_SUNDRY_DEBTORS)


def _reading(party="Seller One", *, rate=18.0, number="INV-1",
             day="2026-04-10", amount=100.0, **extra) -> Invoice:
    fields = dict(
        source_file="inv.pdf", direction="purchase",
        party_gstin=SELLER_GSTIN, party_name=party,
        invoice_number=number, invoice_date=day,
        items=[LineItem(description="Widget", hsn_sac="9983", quantity=1, unit="Nos",
                        rate=amount, amount=amount, taxable_value=amount,
                        gst_rate=rate)],
        taxable_total=amount)
    fields.update(extra)
    return Invoice(**fields)


def _good_bad_good():
    return [_reading("Seller One", number="A"),
            _reading(CLASH, rate=5.0, number="B", party_gstin=CLASH_GSTIN),
            _reading("Seller Three", number="C", party_gstin=THIRD_GSTIN)]


def _extractor(invoices):
    class _Fixed:
        def extract(self, file_bytes, filename):
            return [i.model_copy(deep=True) for i in invoices]
    return _Fixed()


def _org_two_companies(client):
    _signin(client, "admin", "admin@x.com")
    org_id = client.post("/api/v1/orgs",
                         json={"name": "Firm"}).json()["org"]["id"]
    a, b = (client.post(f"/api/v1/orgs/{org_id}/companies",
                        json={"name": name, "gstin": gstin}
                        ).json()["company"]["id"]
            for name, gstin in (("Co A", GSTIN_A), ("Co B", GSTIN_B)))
    return org_id, a, b


@pytest.fixture()
def env(client):
    org_id, a, b = _org_two_companies(client)
    client.post("/api/v1/session/active-company", json={"company_id": a})
    fy = _create_fy(client)
    return {"org": org_id, "a": a, "b": b, "fy": fy}


def _document(client, *invoices):
    """Upload through /extract, with the reader returning ``invoices``."""
    client.app.dependency_overrides[deps.get_extractor] = (
        lambda: _extractor(list(invoices)))
    r = _upload(client)
    assert r.status_code == 202, r.text
    return r.json()["documents"][0]["id"]


def _bridge(client, doc_id):
    return client.post(f"/api/v1/documents/{doc_id}/bridge")


def _items(client, doc_id):
    r = _bridge(client, doc_id)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert all(set(i) == ITEM_KEYS for i in items)
    return items


def _status(client, doc_id):
    return client.get(f"/api/v1/documents/{doc_id}").json()["status"]


def _drafts(client):
    return client.get("/api/v1/vouchers",
                      params={"status": "draft"}).json()["vouchers"]


@contextmanager
def _tenant(engine, env):
    with make_session_factory(engine)() as s, s.begin():
        set_rls_context(s, env["org"], env["a"])
        yield s


def _masters(engine, env):
    """(party names, ledger names) of company A."""
    with _tenant(engine, env) as s:
        company = uuid.UUID(env["a"])
        return ({p.name for p in repo.SqlPartyRepo(s).list_for_company(company)},
                {x.name for x in repo.SqlLedgerRepo(s).list_for_company(company)})


def _store(engine, env, doc_id, *, extraction_json=None, status=None):
    """Force a document's stored fields (states no route produces)."""
    with _tenant(engine, env) as s:
        docs = repo.SqlDocumentRepo(s)
        row = docs.get(uuid.UUID(doc_id))
        docs.update_extraction(
            row.id,
            extraction_json=(row.extraction_json if extraction_json is None
                             else extraction_json),
            status=status or row.status)


def _new_row(engine, env, **fields):
    with _tenant(engine, env) as s:
        return str(repo.SqlDocumentRepo(s).create(
            org_id=uuid.UUID(env["org"]), company_id=uuid.UUID(env["a"]),
            filename="x", **fields).id)


# --- D1.2.2 / D1.2.3: mixed batch, isolation, result contract ---------------
def test_one_bad_invoice_neither_blocks_the_others_nor_leaves_orphans(
        client, engine, env):
    doc = _document(client, *_good_bad_good())
    parties_before, ledgers_before = _masters(engine, env)

    items = _items(client, doc)

    assert [(i["invoice_index"], i["status"]) for i in items] == [
        (0, "created"), (1, "error"), (2, "created")]
    for i in (items[0], items[2]):
        assert i["voucher_status"] == "draft"
        assert i["error_code"] is None and i["message"] is None
    bad = items[1]
    assert bad["error_code"] == "UNRESOLVED_NAME" and CLASH in bad["message"]
    assert bad["voucher_id"] is None and bad["voucher_status"] is None

    assert {v["id"] for v in _drafts(client)} == {
        items[0]["voucher_id"], items[2]["voucher_id"]}
    parties, ledgers = _masters(engine, env)
    assert parties - parties_before == {"Seller One", "Seller Three"}
    # no "Purchase GST 5%": the bad invoice's nominal ledger went with it
    assert ledgers - ledgers_before == {"Purchase GST 18%", "Seller One",
                                        "Seller Three"}
    assert _status(client, doc) == "partially_bridged"
    linked = client.get(f"/api/v1/documents/{doc}").json()["vouchers"]
    assert [v["source_item_key"] for v in linked] == [0, 2]


def test_rebridge_returns_the_same_vouchers_and_creates_nothing(client, env):
    # two identical invoices: position, not content, keeps them apart
    doc = _document(client, _reading(), _reading())
    first = _items(client, doc)
    assert [i["status"] for i in first] == ["created", "created"]
    assert len({i["voucher_id"] for i in first}) == 2
    assert _status(client, doc) == "bridged"

    again = _items(client, doc)
    assert [i["status"] for i in again] == ["existing", "existing"]
    assert [i["voucher_id"] for i in again] == [i["voucher_id"] for i in first]
    assert len(_drafts(client)) == 2
    assert _status(client, doc) == "bridged"


def test_fixing_the_failed_invoice_completes_the_document(client, env):
    doc = _document(client, *_good_bad_good())
    first = _items(client, doc)
    r = client.put(f"/api/v1/documents/{doc}/extraction", json={
        "invoices": [{}, {"party_name": "Seller Two"}, {}]})
    assert r.status_code == 200 and r.json()["status"] == "partially_bridged"

    again = _items(client, doc)
    assert [i["status"] for i in again] == ["existing", "created", "existing"]
    assert again[0]["voucher_id"] == first[0]["voucher_id"]
    assert _status(client, doc) == "bridged"


def test_the_draft_follows_the_reviewed_reading(client, env):
    doc = _document(client, _reading())
    r = client.put(f"/api/v1/documents/{doc}/extraction", json={"invoices": [
        {"party_name": "Corrected Seller", "invoice_date": "2026-05-20",
         "items": [{"description": "Widget", "hsn_sac": "9983", "quantity": 1,
                    "taxable_value": 500, "gst_rate": 18}],
         "invoice_total": 590}]})
    assert r.status_code == 200, r.text

    [item] = _items(client, doc)
    v = client.get(f"/api/v1/vouchers/{item['voucher_id']}").json()["voucher"]
    assert v["date"] == "2026-05-20"
    assert max(Decimal(ln["credit"]) for ln in v["lines"]) == Decimal("590")
    ledgers = client.get("/api/v1/ledgers").json()["ledgers"]
    assert "Corrected Seller" in {x["name"] for x in ledgers}


def test_a_stored_journal_is_ignored_and_recomputed(client, engine, env):
    doc = _document(client, _reading())
    stored = client.get(f"/api/v1/documents/{doc}").json()["extraction"]
    stored["invoices"][0]["journal"] = [
        {"ledger": "Nowhere", "debit": 999999, "credit": 0}]
    _store(engine, env, doc, extraction_json=stored)

    [item] = _items(client, doc)
    v = client.get(f"/api/v1/vouchers/{item['voucher_id']}").json()["voucher"]
    assert max(Decimal(ln["debit"]) for ln in v["lines"]) == Decimal("100")


# --- D1.2.3: typed per-invoice errors ---------------------------------------
def test_date_and_period_errors_are_typed(client, env):
    client.post("/api/v1/financial-years/%s/periods/2/lock" % env["fy"],
                json={"reason": "May filed"})
    doc = _document(client,
                    _reading(day="2026-04-10"),
                    _reading(day="2031-04-10"),
                    _reading(day="10/04/2026"),
                    _reading(day="2026-05-10"))
    items = _items(client, doc)
    assert [i["error_code"] for i in items] == [
        None, "NO_FY", "BAD_DATE", "MONTH_LOCKED"]
    assert all(i["message"] for i in items[1:])
    assert len(_drafts(client)) == 1


@pytest.mark.parametrize("fy_status,code", [
    ("closed", "FY_CLOSED"), ("locked", "FY_LOCKED")])
def test_a_financial_year_that_is_not_open_is_typed(client, engine, env,
                                                    fy_status, code):
    doc = _document(client, _reading())
    with _tenant(engine, env) as s:
        repo.SqlFinancialYearRepo(s).set_status(uuid.UUID(env["fy"]), fy_status)
    [item] = _items(client, doc)
    assert (item["status"], item["error_code"]) == ("error", code)
    assert _drafts(client) == []
    # every invoice was bridgeable but none has a voucher
    assert _status(client, doc) == "partially_bridged"


def test_an_imbalance_reports_the_difference_and_the_lines(client, engine, env,
                                                           monkeypatch):
    real = eb.recompute

    def _unbalanced(inv):
        out = real(inv)
        if out.invoice_number == "B":
            party_line = next(x for x in out.journal if x.credit)
            party_line.credit += 5
        return out

    monkeypatch.setattr(eb, "recompute", _unbalanced)
    doc = _document(client, _reading(number="A"),
                    _reading("Lopsided", rate=5.0, number="B"))
    before = _masters(engine, env)

    items = _items(client, doc)

    assert [i["error_code"] for i in items] == [None, "IMBALANCE"]
    message = items[1]["message"]
    assert "-5.00" in message
    assert "Lopsided Dr 0.00 Cr 110.00" in message
    assert "Purchase GST 5% Dr 100.00 Cr 0.00" in message
    parties, ledgers = _masters(engine, env)
    assert "Lopsided" not in parties | ledgers
    assert "Purchase GST 5%" not in ledgers - before[1]


def test_a_database_error_is_isolated_and_not_echoed(client, engine, env):
    doc = _document(client, _reading("Seller One"),
                    # longer than parties.pincode allows
                    _reading("Long Pincode", rate=5.0,
                             party_pincode="1234567890",
                             party_gstin=CLASH_GSTIN),
                    _reading("Seller Three", party_gstin=THIRD_GSTIN))
    items = _items(client, doc)
    assert [i["status"] for i in items] == ["created", "error", "created"]
    assert items[1]["error_code"] == "INTERNAL_ERROR"
    leaked = items[1]["message"].lower()
    assert not any(w in leaked for w in (
        "insert", "sql", "psycopg", "traceback", "varying", "1234567890"))
    parties, ledgers = _masters(engine, env)
    assert "Long Pincode" not in parties | ledgers
    assert len(_drafts(client)) == 2


def test_a_corrupt_or_empty_invoice_is_one_items_error(client, engine, env):
    doc = _document(client, _reading())
    good = _reading().model_dump()
    zero = _reading(amount=0.0).model_dump()
    _store(engine, env, doc, extraction_json={
        "invoices": [good, "not an invoice", {**good, "items": "x"}, zero]})
    items = _items(client, doc)
    assert [i["error_code"] for i in items] == [
        None, "INVALID_READING", "INVALID_READING", "INVALID_LINES"]


# --- D1.2.3: unbridgeable invoices ------------------------------------------
@pytest.mark.parametrize("unbridgeable", [
    {"direction": "unknown"},
    {"number": ""},                            # error-severity exception
])
def test_one_unbridgeable_invoice_keeps_the_document_partially_bridged(
        client, env, unbridgeable):
    doc = _document(client, _reading(), _reading(**unbridgeable))
    items = _items(client, doc)
    assert [i["status"] for i in items] == ["created", "error"]
    assert items[1]["error_code"] == "NOT_BRIDGEABLE"
    assert _status(client, doc) == "partially_bridged"
    # bridging again changes nothing while that invoice stays unbooked
    assert [i["status"] for i in _items(client, doc)] == ["existing", "error"]
    assert _status(client, doc) == "partially_bridged"


def test_unbridgeable_invoices_are_reported_and_can_be_fixed(client, env):
    doc = _document(client, _reading(),
                    _reading(number=""),               # error-severity exception
                    _reading(direction="unknown"))
    items = _items(client, doc)
    assert [i["error_code"] for i in items] == [
        None, "NOT_BRIDGEABLE", "NOT_BRIDGEABLE"]
    assert "MISSING_INVOICE_NUMBER" in items[1]["message"]
    assert "direction" in items[2]["message"]
    assert _status(client, doc) == "partially_bridged"

    r = client.put(f"/api/v1/documents/{doc}/extraction", json={
        "invoices": [{}, {"invoice_number": "INV-2"},
                     {"direction": "purchase"}]})
    assert r.status_code == 200, r.text
    assert [i["status"] for i in _items(client, doc)] == [
        "existing", "created", "created"]
    assert _status(client, doc) == "bridged"      # every invoice is booked


def test_all_unbridgeable_is_422_and_writes_nothing(client, engine, env):
    doc = _document(client, _reading(number=""),
                    _reading(direction="unknown"))
    before = _masters(engine, env)
    r = _bridge(client, doc)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert [i["error_code"] for i in detail["items"]] == [
        "NOT_BRIDGEABLE", "NOT_BRIDGEABLE"]
    assert detail["message"]
    assert _status(client, doc) == "extracted"
    assert _drafts(client) == [] and _masters(engine, env) == before


@pytest.mark.parametrize("reading", [
    {}, {"invoices": []}, {"invoices": None}, {"invoices": "junk"}])
def test_an_empty_reading_is_422_with_status_unchanged(client, engine, env,
                                                       reading):
    doc = _document(client, _reading())
    _store(engine, env, doc, extraction_json=reading)
    r = _bridge(client, doc)
    assert r.status_code == 422, r.text
    assert _status(client, doc) == "extracted"


# --- D1.2.2: documents that are never bridged -------------------------------
def test_a_gstr2a_document_is_refused(client, engine, env):
    reading = extraction_payload([_reading(source="gstr2a")])
    for fields in (
            # what the retired v1 GSTR-2A import stored (D6)
            {"kind": "gstr2a", "status": "extracted",
             "extraction_json": reading},
            # 2A rows mislabelled as an invoice document
            {"kind": "invoice", "status": "extracted",
             "extraction_json": reading}):
        doc = _new_row(engine, env, **fields)
        assert _bridge(client, doc).status_code == 422, fields
        assert _status(client, doc) == "extracted"
    assert _drafts(client) == []


def test_non_invoice_failed_and_unextracted_documents_are_refused(
        client, engine, env):
    reading = extraction_payload([_reading()])
    for kind, status, expected in (("bank_statement", "extracted", 422),
                                   ("invoice", "failed", 422),
                                   ("invoice", "uploaded", 409)):
        doc = _new_row(engine, env, kind=kind, status=status,
                       extraction_json=reading)
        assert _bridge(client, doc).status_code == expected, (kind, status)
        assert _status(client, doc) == status
    assert _drafts(client) == []


# --- D1.2.3: the cap --------------------------------------------------------
def test_the_invoice_cap_is_enforced(client, engine, env, monkeypatch):
    assert eb.MAX_INVOICES_PER_DOCUMENT == 500
    doc = _document(client, _reading())
    one = _reading().model_dump()
    _store(engine, env, doc, extraction_json={"invoices": [one] * 501})
    assert _bridge(client, doc).status_code == 413
    assert _drafts(client) == [] and _status(client, doc) == "extracted"

    monkeypatch.setattr(eb, "MAX_INVOICES_PER_DOCUMENT", 2)
    _store(engine, env, doc, extraction_json={"invoices": [one] * 2})
    assert len(_items(client, doc)) == 2           # exactly at the cap is fine


# --- re-bridge safety (more in test_rebridge.py) ----------------------------
def test_rebridge_never_touches_or_duplicates_an_existing_voucher(client, env):
    doc = _document(client, _reading("Seller One"), _reading("Seller Two"))
    posted, edited = (i["voucher_id"] for i in _items(client, doc))
    assert client.post(f"/api/v1/vouchers/{posted}/post").status_code == 200
    assert client.put(f"/api/v1/vouchers/{edited}",
                      json={"narration": "checked by CA"}).status_code == 200

    items = _items(client, doc)
    assert [(i["status"], i["voucher_id"], i["voucher_status"])
            for i in items] == [("existing", posted, "posted"),
                                ("existing", edited, "draft")]
    v = client.get(f"/api/v1/vouchers/{edited}").json()["voucher"]
    assert v["narration"] == "checked by CA"

    # a flipped direction must not book the same invoice again as a sale
    r = client.put(f"/api/v1/documents/{doc}/extraction",
                   json={"invoices": [{"direction": "sale"}, {}]})
    assert r.status_code == 200, r.text
    assert [i["voucher_id"] for i in _items(client, doc)] == [posted, edited]

# --- D1.2.2: tenancy + authz ------------------------------------------------
def test_another_companys_document_is_404(client, env):
    doc = _document(client, _reading())
    client.post("/api/v1/session/active-company",
                json={"company_id": env["b"]})
    _create_fy(client)
    assert _bridge(client, doc).status_code == 404
    assert _bridge(client, str(uuid.uuid4())).status_code == 404
    assert _drafts(client) == []
    client.post("/api/v1/session/active-company",
                json={"company_id": env["a"]})
    assert _drafts(client) == [] and _status(client, doc) == "extracted"


def test_the_company_is_checked_even_if_rls_let_the_row_through(client, env):
    """Defence in depth: a repo that returns a foreign document is still 404."""
    from app.ports import dto
    foreign = dto.Document(
        id=uuid.uuid4(), org_id=uuid.UUID(env["org"]),
        company_id=uuid.UUID(env["b"]), filename="x", storage_ref=None,
        kind="invoice", extraction_json=extraction_payload([_reading()]),
        status="extracted", created_by=None)

    class _Leaky:
        def get(self, document_id):
            return foreign

    client.app.dependency_overrides[deps.get_document_repo] = lambda: _Leaky()
    try:
        assert _bridge(client, str(foreign.id)).status_code == 404
    finally:
        del client.app.dependency_overrides[deps.get_document_repo]


@pytest.mark.parametrize("role,expected", [("auditor", 403),
                                           ("accountant", 200)])
def test_bridging_needs_voucher_write(client, env, role, expected):
    doc = _document(client, _reading())
    client.post(f"/api/v1/orgs/{env['org']}/invitations",
                json={"email": "u@x.com",
                      "grants": [{"company_id": env["a"], "role": role}]})
    other = _new_client(client)
    _signin(other, "other", "u@x.com")
    assert _bridge(other, doc).status_code == expected


# --- D1.2.1: the service on its own -----------------------------------------
def _service_setup(session, org_id, company_id, invoices):
    masters_seed.seed_company_masters(
        org_id=org_id, company_id=company_id,
        groups=repo.SqlAccountGroupRepo(session),
        ledgers=repo.SqlLedgerRepo(session),
        voucher_types=repo.SqlVoucherTypeRepo(session))
    # A company made through the API already has FY 2026-27 (plan 0010 K3).
    if not repo.SqlFinancialYearRepo(session).list_for_company(company_id):
        periods.create_financial_year(
            fy_repo=repo.SqlFinancialYearRepo(session),
            period_repo=repo.SqlFinancialPeriodRepo(session), org_id=org_id,
            company_id=company_id, start_date=dt.date(2026, 4, 1),
            end_date=dt.date(2027, 3, 31), label="2026-27")
    with use_company(_company()):
        reading = extraction_payload([classify(i) for i in invoices])
    return repo.SqlDocumentRepo(session).create(
        org_id=org_id, company_id=company_id, filename="x.pdf",
        status="extracted", extraction_json=reading)


def _company():
    return company_config_from_fields(
        name="Co", gstin=GSTIN_A, state_code="27", pan="",
        registration_type="Regular", address="", pincode="",
        stock_enabled=True)


def _run(session, document, savepoint=None):
    ports = eb.BridgePorts(
        document_repo=repo.SqlDocumentRepo(session),
        voucher_repo=repo.SqlVoucherRepo(session),
        voucher_type_repo=repo.SqlVoucherTypeRepo(session),
        ledger_repo=repo.SqlLedgerRepo(session),
        account_group_repo=repo.SqlAccountGroupRepo(session),
        party_repo=repo.SqlPartyRepo(session),
        financial_year_repo=repo.SqlFinancialYearRepo(session),
        period_repo=repo.SqlFinancialPeriodRepo(session))
    with use_company(_company()):
        return eb.bridge_document(document, ports,
                                  savepoint=savepoint or session.begin_nested)


def test_service_works_without_http_using_the_injected_savepoint(
        db, set_tenant, seed_org_company):
    org_id, company_id = seed_org_company
    set_tenant(org_id, company_id)
    document = _service_setup(db, org_id, company_id, _good_bad_good())
    opened = []

    def _savepoint():
        opened.append(True)
        return db.begin_nested()

    results = _run(db, document, _savepoint)

    assert [r.status for r in results] == ["created", "error", "created"]
    assert len(opened) == 3                      # one boundary per invoice
    assert repo.SqlPartyRepo(db).find_by_name(company_id, CLASH) is None
    assert repo.SqlDocumentRepo(db).get(document.id).status == (
        "partially_bridged")


def test_concurrent_bridges_of_one_document_are_serialised(engine, client):
    """The second bridge waits on the document row, then sees the first one's
    vouchers instead of racing it."""
    org, a, _b = _org_two_companies(client)
    org_id, company_id = uuid.UUID(org), uuid.UUID(a)
    factory = make_session_factory(engine)
    with factory() as s, s.begin():
        set_rls_context(s, org_id, company_id)
        document = _service_setup(s, org_id, company_id, [_reading()])

    second: list = []

    def _second():
        with factory() as s, s.begin():
            set_rls_context(s, org_id, company_id)
            s.execute(text("SET LOCAL lock_timeout = '20s'"))
            second.extend(_run(s, document))

    thread = threading.Thread(target=_second)
    with factory() as s, s.begin():
        set_rls_context(s, org_id, company_id)
        first = _run(s, document)
        thread.start()
        thread.join(timeout=1.5)
        assert thread.is_alive()                 # blocked until we commit
    thread.join(timeout=30)

    assert [r.status for r in first] == ["created"]
    assert [(r.status, r.voucher_id) for r in second] == [
        ("existing", first[0].voucher_id)]


def test_create_voucher_rejects_another_companys_source_document(env, client):
    """`POST /vouchers` with source='extraction' must not accept another
    company's `source_document_id`. Postgres FK checks bypass RLS, so without the
    ownership check a crafted extraction voucher could be stamped with company A's
    document while posted in company B — the same FK-bypasses-RLS class as the
    other master refs (see vouchers.CrossCompanyReference)."""
    # env makes active company A; this document belongs to A.
    doc_a = _document(client, _reading())

    # Switch to company B (same org) and seed its own masters via its FY.
    client.post("/api/v1/session/active-company", json={"company_id": env["b"]})
    fy_b = _create_fy(client)
    body = _balanced_draft_body(fy_b, _journal_type(client),
                                _ledgers_by_code(client))
    body.update(source="extraction", source_document_id=doc_a, source_item_key=0)

    # B's own fy/voucher-type/ledgers are valid; only the source document is A's.
    r = client.post("/api/v1/vouchers", json=body)
    assert r.status_code == 404, r.text
    assert client.get("/api/v1/vouchers").json()["vouchers"] == []
