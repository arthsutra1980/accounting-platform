"""B2.3/B2.5 integration: full login → me → logout against a mocked Google,
and 401 on protected routes without a session."""
from __future__ import annotations


def test_login_redirects_and_sets_oauth_cookie(client):
    r = client.get("/api/v1/auth/login")
    assert r.status_code == 307
    assert "accounts.google.test" in r.headers["location"]
    assert "lf_oauth" in r.cookies


def test_full_login_me_logout(client):
    client.get("/api/v1/auth/login")                      # sets state+PKCE cookie
    r = client.get("/api/v1/auth/callback",
                   params={"code": "authcode", "state": "test-state"})
    assert r.status_code == 307                         # redirect into the app
    assert client.cookies.get("lf_session")             # session cookie set

    r = client.get("/api/v1/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["email"] == "new@x.com"
    assert body["user"]["status"] == "active"
    assert body["memberships"] == [] and body["orgs"] == []
    assert body["active_org_id"] is None                # new user must onboard

    assert client.post("/api/v1/auth/logout").status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401  # session destroyed


def test_me_requires_authentication(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_callback_rejects_mismatched_state(client):
    client.get("/api/v1/auth/login")
    r = client.get("/api/v1/auth/callback",
                   params={"code": "authcode", "state": "not-the-state"})
    # a browser page: bounce to the login screen, not raw JSON, and no session
    assert r.status_code == 307
    assert r.headers["location"].endswith("/login?error=expired")
    assert not client.cookies.get("lf_session")


def test_callback_without_oauth_cookie_redirects_to_login(client):
    # the browser lost the cookie (in-app browser hand-off, blocked cookies)
    r = client.get("/api/v1/auth/callback",
                   params={"code": "authcode", "state": "test-state"})
    assert r.status_code == 307
    assert r.headers["location"].endswith("/login?error=expired")


def test_callback_cancelled_at_google_redirects_to_login(client):
    client.get("/api/v1/auth/login")
    r = client.get("/api/v1/auth/callback", params={"error": "access_denied"})
    assert r.status_code == 307
    assert r.headers["location"].endswith("/login?error=cancelled")


def test_repeat_callback_with_live_session_goes_into_app(client):
    # reload / back button / double request on an already-used callback URL
    client.get("/api/v1/auth/login")
    url_params = {"code": "authcode", "state": "test-state"}
    assert client.get("/api/v1/auth/callback", params=url_params).status_code == 307
    r = client.get("/api/v1/auth/callback", params=url_params)
    assert r.status_code == 307
    assert "/login" not in r.headers["location"]
    assert client.get("/api/v1/auth/me").status_code == 200


def test_returning_user_reuses_same_identity(client):
    # first sign-in creates the user
    client.get("/api/v1/auth/login")
    client.get("/api/v1/auth/callback", params={"code": "c", "state": "test-state"})
    client.post("/api/v1/auth/logout")
    # second sign-in (same google_sub) must not create a duplicate user
    client.get("/api/v1/auth/login")
    client.get("/api/v1/auth/callback", params={"code": "c", "state": "test-state"})
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["email"] == "new@x.com"
