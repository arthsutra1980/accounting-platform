"""invite_email + invite_labels rendering and escaping (plan 0002 follow-up)."""
from __future__ import annotations

from app.services.email_templates import invite_email, invite_labels


def test_invite_labels_single_grant_reads_naturally():
    role_label, company_label = invite_labels([("accountant", "Sunrise Electronics")])
    assert role_label == "an Accountant"
    assert company_label == "Sunrise Electronics"
    role_label, _ = invite_labels([("business_owner", "Co")])
    assert role_label == "a Business Owner"


def test_invite_labels_org_scoped_and_multiple():
    # org-scoped grant (no company) → "all companies"
    assert invite_labels([("org_admin", None)])[1] == "all companies"
    # multiple named companies → neutral role + "N companies"
    role_label, company_label = invite_labels(
        [("accountant", "A"), ("auditor", "B"), ("accountant", "C")])
    assert role_label == "a team member" and company_label == "3 companies"


def test_invite_email_contains_all_fields():
    subject, text, html = invite_email(
        inviter_name="Asha Rao", org_name="Mehra & Co", role_label="an Accountant",
        company_label="Sunrise Electronics",
        accept_url="http://localhost:3000/invite/accept?token=abc123",
        expires_on="03 Dec 2026")
    for blob in (text, html):
        assert "Asha Rao" in blob
        assert "Sunrise Electronics" in blob
        assert "token=abc123" in blob
        assert "03 Dec 2026" in blob
    assert "Mehra & Co" in text               # plaintext: raw ampersand
    assert "Ledgerline" in subject and "Mehra & Co" in subject


def test_invite_route_sends_html_and_text(client):
    from app.ports.identity_provider import ExternalIdentity
    client.idp.identity = ExternalIdentity(google_sub="admin", email="asha@x.com",
                                           name="Asha Rao", email_verified=True)
    client.get("/api/v1/auth/login")
    client.get("/api/v1/auth/callback", params={"code": "c", "state": "test-state"})
    org_id = client.post("/api/v1/orgs", json={"name": "Mehra & Co"}).json()["org"]["id"]
    company_id = client.post(f"/api/v1/orgs/{org_id}/companies",
                             json={"name": "Sunrise", "gstin": "27AAAAA0000A1Z5"}
                             ).json()["company"]["id"]
    client.post(f"/api/v1/orgs/{org_id}/invitations",
                json={"email": "worker@x.com",
                      "grants": [{"company_id": company_id, "role": "accountant"}]})
    sent = client.emails[-1]
    assert sent["html"] and "Accept invitation" in sent["html"]
    assert "Sunrise" in sent["html"] and "Asha Rao" in sent["html"]
    assert "invite/accept?token=" in sent["html"]
    assert sent["text"] and "Sunrise" in sent["text"]


def test_html_escapes_interpolated_values():
    _s, _t, html = invite_email(
        inviter_name='<script>alert(1)</script>', org_name='A & B "Co"',
        role_label="an Accountant", company_label="C",
        accept_url="http://x/accept?token=a&b=2", expires_on="x")
    # raw HTML-significant chars must be escaped in the HTML body
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "A &amp; B &#34;Co&#34;" in html
    # the accept_url's & is escaped too
    assert "token=a&amp;b=2" in html
