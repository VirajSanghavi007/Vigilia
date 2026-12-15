"""Unit tests for the read-only audit API: listing, paging, filters, a single
event with its row check, and whole-chain verification, over the in-memory
audit log (tests/auth_fakes.py) that seals rows with the real hashing."""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from vigilia.domain.audit import ACCESS_DENIED, LOGIN, LOGIN_FAILED, NewAuditEvent


@pytest.fixture
def api(auth_api):
    auth_api.store.add_user("olga", "auditor")
    auth_api.store.add_user("alice", "analyst")
    assert auth_api.login("olga").status_code == 200  # event 1: olga's LOGIN
    return auth_api


def add(api, n: int, **kw) -> None:
    for _ in range(n):
        api.clock.advance(seconds=1)
        base = {"occurred_at": api.clock.now, "action": LOGIN_FAILED, "result": "failure", "actor_username": "bob"}
        api.audit.append_unchecked(NewAuditEvent(**(base | kw)))


def ids(resp) -> list[str]:
    return [e["event_id"] for e in resp.json()["items"]]


class TestList:
    def test_newest_first_with_every_field(self, api):
        add(api, 2, details={"reason": "bad_password"}, ip="10.0.0.9")
        r = api.client.get("/v1/audit")
        assert r.status_code == 200
        assert ids(r) == ["3", "2", "1"]
        assert r.json()["next_cursor"] is None
        top, first = r.json()["items"][0], r.json()["items"][-1]
        assert top["details"] == {"reason": "bad_password"}
        assert (top["ip"], top["actor_user_id"], top["result"]) == ("10.0.0.9", None, "failure")
        e1 = api.audit.events[0]
        assert first == {
            "event_id": "1", "occurred_at": "2026-03-02T09:00:00Z", "actor_user_id": "1", "actor_username": "olga",
            "action": LOGIN, "result": "success", "target": None, "ip": "testclient", "user_agent": "testclient",
            "session_id": e1.session_id, "details": {"method": "password", "mfa_enrollment_required": False}, "prev_hash": "00" * 32, "row_hash": e1.row_hash.hex(),
        }  # fmt: skip
        assert top["prev_hash"] == api.audit.events[1].row_hash.hex()

    def test_pages_with_a_cursor_until_the_end(self, api):
        add(api, 4)
        seen, cursor = [], None
        while True:
            r = api.client.get("/v1/audit", params={"limit": 2} | ({"cursor": cursor} if cursor else {}))
            seen += ids(r)
            cursor = r.json()["next_cursor"]
            if cursor is None:
                break
        assert seen == ["5", "4", "3", "2", "1"]

    def test_default_limit_is_50(self, api):
        add(api, 60)
        r = api.client.get("/v1/audit")
        assert len(ids(r)) == 50 and r.json()["next_cursor"] is not None

    def test_filters(self, api):
        add(api, 2)
        add(api, 1, action=ACCESS_DENIED, result="denied", actor_username="alice")
        get = lambda **p: ids(api.client.get("/v1/audit", params=p))  # noqa: E731
        assert get(action=[LOGIN, ACCESS_DENIED]) == ["4", "1"]
        assert get(result="denied") == ["4"]
        assert get(actor="olga") == ["1"]
        t = api.audit.events[1].occurred_at
        assert get(start=t.isoformat()) == ["4", "3", "2"]
        assert get(end=t.isoformat()) == ["1"]
        assert get(start=t.isoformat(), end=(t + timedelta(seconds=1)).isoformat()) == ["2"]

    @pytest.mark.parametrize(
        ("params", "detail"),
        [({"cursor": "!!!"}, "Malformed page cursor"), ({"limit": 0}, "limit must be between 1 and 200"),
         ({"limit": 201}, "limit must be between 1 and 200")],
    )  # fmt: skip
    def test_bad_query_is_400(self, api, params, detail):
        r = api.client.get("/v1/audit", params=params)
        assert r.status_code == 400 and detail in r.json()["detail"]

    @pytest.mark.parametrize("params", [{"result": "ok"}, {"actor": "a" * 64}, {"cursor": "a" * 41}, {"limit": "x"}])
    def test_malformed_parameters_are_422(self, api, params):
        assert api.client.get("/v1/audit", params=params).status_code == 422

    def test_audit_down_is_503(self, api):
        api.audit.down = True
        r = api.client.get("/v1/audit")
        assert (r.status_code, r.json()["detail"]) == (503, "Audit store down")


class TestVerify:
    def test_intact_chain(self, api):
        add(api, 3)
        api.clock.advance(minutes=1)
        r = api.client.get("/v1/audit/verify")
        assert r.status_code == 200
        assert r.json() == {
            "ok": True, "checked": 4, "head_event_id": "4", "head_hash": api.audit.events[-1].row_hash.hex(),
            "first_bad_event_id": None, "reason": None, "verified_at": "2026-03-02T09:01:03Z",
        }  # fmt: skip

    def test_edited_row_is_reported(self, api):
        add(api, 3)
        api.audit.events[2] = dataclasses.replace(api.audit.events[2], actor_username="mallory")
        body = api.client.get("/v1/audit/verify").json()
        assert (body["ok"], body["checked"], body["first_bad_event_id"]) == (False, 2, "3")
        assert body["reason"] == "Stored hash does not match the event's contents"
        assert body["head_event_id"] == "2"

    def test_empty_log(self, auth_api):
        auth_api.store.add_user("olga", "auditor")
        auth_api.login("olga")
        auth_api.audit.events.clear()
        body = auth_api.client.get("/v1/audit/verify").json()
        assert (body["ok"], body["checked"], body["head_event_id"], body["head_hash"]) == (True, 0, None, None)

    def test_audit_down_is_503(self, api):
        api.audit.down = True
        assert api.client.get("/v1/audit/verify").status_code == 503


class TestGet:
    def test_first_event_links_to_genesis(self, api):
        r = api.client.get("/v1/audit/1")
        assert r.status_code == 200
        body = r.json()
        assert (body["event"]["event_id"], body["previous_event_id"]) == ("1", None)
        assert body["check"] == {"row_hash_valid": True, "linked_to_previous": True, "ok": True}

    def test_later_event_names_its_predecessor(self, api):
        add(api, 2)
        body = api.client.get("/v1/audit/3").json()
        assert (body["event"]["actor_username"], body["previous_event_id"], body["check"]["ok"]) == ("bob", "2", True)

    def test_tampered_event_fails_its_check(self, api):
        add(api, 2)
        api.audit.events[2] = dataclasses.replace(api.audit.events[2], result="success")
        assert api.client.get("/v1/audit/3").json()["check"] == {
            "row_hash_valid": False, "linked_to_previous": True, "ok": False}  # fmt: skip

    def test_edited_predecessor_breaks_the_link(self, api):
        add(api, 2)
        api.audit.events[1] = dataclasses.replace(api.audit.events[1], row_hash=b"\x07" * 32)
        assert api.client.get("/v1/audit/3").json()["check"] == {
            "row_hash_valid": True, "linked_to_previous": False, "ok": False}  # fmt: skip

    def test_missing_predecessor_breaks_the_link(self, api):
        add(api, 2)
        del api.audit.events[1]
        body = api.client.get("/v1/audit/3").json()
        assert (body["previous_event_id"], body["check"]["linked_to_previous"]) == (None, False)

    @pytest.mark.parametrize("event_id", ["0", "-5", "99"])
    def test_no_such_event_is_404(self, api, event_id):
        r = api.client.get(f"/v1/audit/{event_id}")
        assert (r.status_code, r.json()["detail"]) == (404, "No such audit event")

    def test_zero_does_not_reach_the_store(self, api, monkeypatch):
        monkeypatch.setattr(api.audit, "get_with_previous", lambda i: pytest.fail("store called"))
        assert api.client.get("/v1/audit/0").status_code == 404

    def test_non_numeric_id_is_422(self, api):
        assert api.client.get("/v1/audit/abc").status_code == 422

    def test_audit_down_is_503(self, api):
        api.audit.down = True
        assert api.client.get("/v1/audit/1").status_code == 503
