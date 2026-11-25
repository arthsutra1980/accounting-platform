"""Unit tests for RedisSessionStore (B2.1), using a fakeredis client."""
from __future__ import annotations

import time
import uuid

import fakeredis
import pytest

from app.adapters.sessions.redis_session_store import RedisSessionStore


@pytest.fixture()
def store():
    client = fakeredis.FakeStrictRedis(decode_responses=True)
    return RedisSessionStore(client, ttl_seconds=1000)


def test_create_and_get(store):
    uid, org, comp = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    s = store.create(user_id=uid, active_org_id=org, active_company_id=comp)
    assert s.session_id
    got = store.get(s.session_id)
    assert got.user_id == uid
    assert got.active_org_id == org and got.active_company_id == comp
    assert store.get("no-such-session") is None


def test_set_active_switches_context(store):
    uid = uuid.uuid4()
    s = store.create(user_id=uid)                     # no active context yet
    assert store.get(s.session_id).active_org_id is None
    org, comp = uuid.uuid4(), uuid.uuid4()
    store.set_active(s.session_id, active_org_id=org, active_company_id=comp)
    got = store.get(s.session_id)
    assert got.active_org_id == org and got.active_company_id == comp
    assert store.set_active("missing", active_org_id=org) is None


def test_destroy_one(store):
    uid = uuid.uuid4()
    s = store.create(user_id=uid)
    store.destroy(s.session_id)
    assert store.get(s.session_id) is None
    assert store.list_for_user(uid) == []


def test_destroy_all_for_user_revokes_every_session(store):
    uid = uuid.uuid4()
    other = uuid.uuid4()
    s1 = store.create(user_id=uid)
    s2 = store.create(user_id=uid)
    s3 = store.create(user_id=other)
    assert set(store.list_for_user(uid)) == {s1.session_id, s2.session_id}
    count = store.destroy_all_for_user(uid)
    assert count == 2
    assert store.get(s1.session_id) is None
    assert store.get(s2.session_id) is None
    # another user's session is untouched
    assert store.get(s3.session_id) is not None


def test_session_expires(store):
    short = RedisSessionStore(store._r, ttl_seconds=1000)
    uid = uuid.uuid4()
    s = short.create(user_id=uid)
    # simulate TTL elapsing: expire the blob in 1ms
    short._r.pexpire(f"sess:{s.session_id}", 1)
    time.sleep(0.02)
    assert short.get(s.session_id) is None
