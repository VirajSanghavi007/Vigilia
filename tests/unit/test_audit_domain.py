"""Unit tests for domain/audit: event validation, the canonical hash
contract, row and chain checks, cursors and query validation."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone

import pytest

from vigilia.domain.audit import (
    GENESIS_HASH,
    HASH_VERSION,
    MAX_PAGE_SIZE,
    AuditFilter,
    InvalidAuditQuery,
    NewAuditEvent,
    canonical_bytes,
    check_row,
    compute_hash,
    decode_cursor,
    encode_cursor,
    seal,
    validate_query,
    verify_chain,
)

T0 = datetime(2026, 3, 1, 9, 0, 0, 123456, tzinfo=UTC)


def ev(i: int = 0, **kw) -> NewAuditEvent:
    base = {"occurred_at": T0 + timedelta(seconds=i), "action": "auth.login", "result": "success",
            "actor_user_id": 7, "actor_username": "alice", "ip": "10.0.0.1"}  # fmt: skip
    return NewAuditEvent(**(base | kw))


def chain(n: int):
    out, prev = [], GENESIS_HASH
    for i in range(1, n + 1):
        e = seal(i, ev(i), prev)
        out.append(e)
        prev = e.row_hash
    return out


class TestNewEvent:
    def test_needs_a_timezone(self):
        with pytest.raises(ValueError, match="timezone-aware"):
            ev(occurred_at=datetime(2026, 1, 1))  # noqa: DTZ001 (the point of the test)

    def test_result_must_be_known(self):
        with pytest.raises(ValueError, match="result must be one of"):
            ev(result="ok")

    @pytest.mark.parametrize("value", [1.5, [1], {"a": 1}, b"x"])
    def test_details_reject_values_jsonb_could_change(self, value):
        with pytest.raises(ValueError, match="must be a str, int, bool or None"):
            ev(details={"k": value})

    def test_details_reject_non_string_keys(self):
        with pytest.raises(ValueError, match="must be a str"):
            ev(details={1: "x"})

    def test_details_accept_scalars(self):
        assert ev(details={"a": "x", "b": 1, "c": True, "d": None}).details["c"] is True


class TestHashContract:
    def test_canonical_bytes_are_sorted_compact_json_with_every_field(self):
        e = ev(target="t", user_agent="ua", session_id="s", details={"z": 1, "a": "é"})
        body = json.loads(canonical_bytes(5, e, b"\x01" * 32))
        assert body == {
            "v": HASH_VERSION, "event_id": 5, "occurred_at": "2026-03-01T09:00:00.123456Z",
            "actor_user_id": 7, "actor_username": "alice", "action": "auth.login", "result": "success",
            "target": "t", "ip": "10.0.0.1", "user_agent": "ua", "session_id": "s",
            "details": {"z": 1, "a": "é"}, "prev_hash": "01" * 32,
        }  # fmt: skip
        raw = canonical_bytes(5, e, b"\x01" * 32)
        assert b" " not in raw.replace(b"auth.login", b"")
        assert "é".encode() in raw  # not \u escaped
        assert raw.index(b'"action"') < raw.index(b'"actor_user_id"') < raw.index(b'"v"')

    def test_golden_hash_pins_the_format(self):
        # If this changes, every stored row stops verifying: bump HASH_VERSION
        # and migrate instead of updating this value.
        e = NewAuditEvent(occurred_at=datetime(2026, 1, 1, tzinfo=UTC), action="auth.login", result="success")
        expected = (
            b'{"action":"auth.login","actor_user_id":null,"actor_username":null,"details":{},"event_id":1,'
            b'"ip":null,"occurred_at":"2026-01-01T00:00:00.000000Z","prev_hash":"' + b"00" * 32 + b'",'
            b'"result":"success","session_id":null,"target":null,"user_agent":null,"v":1}'
        )
        assert canonical_bytes(1, e, GENESIS_HASH) == expected
        assert compute_hash(1, e, GENESIS_HASH) == hashlib.sha256(expected).digest()

    def test_timestamp_is_normalized_to_utc(self):
        local = T0.astimezone(timezone(timedelta(hours=5, minutes=30)))
        assert canonical_bytes(1, ev(occurred_at=local), GENESIS_HASH) == canonical_bytes(1, ev(), GENESIS_HASH)

    def test_every_field_changes_the_hash(self):
        base = ev(target="t", user_agent="ua", session_id="s", details={"a": 1})
        h = compute_hash(1, base, GENESIS_HASH)
        changes = {
            "occurred_at": T0 + timedelta(microseconds=1), "action": "auth.logout", "result": "failure",
            "actor_user_id": 8, "actor_username": "bob", "target": "u", "ip": "10.0.0.2",
            "user_agent": "ub", "session_id": "r", "details": {"a": 2},
        }  # fmt: skip
        for name, value in changes.items():
            assert compute_hash(1, dataclasses.replace(base, **{name: value}), GENESIS_HASH) != h, name
        assert compute_hash(2, base, GENESIS_HASH) != h
        assert compute_hash(1, base, b"\x01" * 32) != h

    def test_seal_copies_fields_and_hashes(self):
        e = ev(details={"k": "v"})
        s = seal(3, e, b"\x02" * 32)
        assert (s.event_id, s.prev_hash, s.action, s.details) == (3, b"\x02" * 32, "auth.login", {"k": "v"})
        assert s.row_hash == compute_hash(3, e, b"\x02" * 32)
        assert s.details is not e.details


class TestRowCheck:
    def test_first_event_links_to_genesis(self):
        first = chain(1)[0]
        assert check_row(first, None).ok

    def test_later_event_needs_its_predecessor(self):
        a, b = chain(2)
        assert check_row(b, a).ok
        missing = check_row(b, None)
        assert missing.row_hash_valid and not missing.linked_to_previous and not missing.ok

    def test_edited_row_fails_its_own_hash(self):
        a, b = chain(2)
        c = check_row(dataclasses.replace(b, actor_username="mallory"), a)
        assert not c.row_hash_valid and c.linked_to_previous and not c.ok

    def test_wrong_predecessor_does_not_link(self):
        a, b, c = chain(3)
        assert not check_row(c, a).linked_to_previous  # wrong id
        assert not check_row(b, dataclasses.replace(a, row_hash=b"\x09" * 32)).linked_to_previous
        # Right hash, wrong position: the ID must line up too.
        assert not check_row(c, dataclasses.replace(b, event_id=1)).linked_to_previous

    def test_first_event_must_have_genesis_prev(self):
        e = seal(1, ev(), b"\x01" * 32)
        assert not check_row(e, None).linked_to_previous

    def test_only_event_1_may_link_to_genesis(self):
        # A later event re-sealed onto the genesis hash (someone rebuilding
        # the chain after deleting its start) must not pass as linked.
        e = seal(3, ev(), GENESIS_HASH)
        c = check_row(e, None)
        assert c.row_hash_valid and not c.linked_to_previous


class TestVerifyChain:
    def test_empty_chain_is_ok(self):
        r = verify_chain([])
        assert (r.ok, r.checked, r.head_event_id, r.head_hash) == (True, 0, None, None)

    def test_intact_chain(self):
        events = chain(5)
        r = verify_chain(events)
        assert (r.ok, r.checked, r.head_event_id, r.head_hash, r.reason) == (True, 5, 5, events[-1].row_hash, None)

    def test_gap(self):
        events = chain(5)
        r = verify_chain(events[:2] + events[3:])
        assert (r.ok, r.checked, r.first_bad_event_id, r.reason) == (False, 2, 3, "Event 3 is missing")
        assert (r.head_event_id, r.head_hash) == (2, events[1].row_hash)

    def test_missing_first_event(self):
        r = verify_chain(chain(3)[1:])
        assert (r.ok, r.checked, r.first_bad_event_id, r.head_event_id) == (False, 0, 1, None)

    def test_duplicate(self):
        events = chain(3)
        r = verify_chain([events[0], events[1], events[1], events[2]])
        assert (r.first_bad_event_id, r.reason) == (3, "Event 3 is out of order or duplicated")

    def test_broken_link(self):
        events = chain(3)
        bad = seal(3, ev(3), b"\x05" * 32)
        r = verify_chain([*events[:2], bad])
        assert (r.ok, r.checked, r.first_bad_event_id, r.reason) == (False, 2, 3, "Does not link to the previous event's hash")

    def test_edited_contents(self):
        events = chain(3)
        events[1] = dataclasses.replace(events[1], result="failure")
        r = verify_chain(events)
        assert (r.ok, r.checked, r.first_bad_event_id) == (False, 1, 2)
        assert r.reason == "Stored hash does not match the event's contents"

    def test_truncated_tail_still_verifies(self):
        # The documented limit: rows cut off the end leave a valid chain.
        assert verify_chain(chain(5)[:3]).ok

    def test_reads_lazily_from_an_iterator(self):
        assert verify_chain(iter(chain(4))).checked == 4


class TestCursorAndQuery:
    @pytest.mark.parametrize("n", [1, 9, 10**12, 2**63 - 1])
    def test_cursor_round_trips_without_padding(self, n):
        c = encode_cursor(n)
        assert "=" not in c
        assert decode_cursor(c) == n

    @pytest.mark.parametrize("bad", ["!!!", "YWJj", "", "w6k"])
    def test_malformed_cursor(self, bad):
        with pytest.raises(InvalidAuditQuery, match="Malformed page cursor"):
            decode_cursor(bad)

    def test_limits(self):
        validate_query(AuditFilter(), 1)
        validate_query(AuditFilter(), MAX_PAGE_SIZE)
        for bad in (0, MAX_PAGE_SIZE + 1):
            with pytest.raises(InvalidAuditQuery, match="limit must be between 1 and 200"):
                validate_query(AuditFilter(), bad)

    def test_time_window(self):
        validate_query(AuditFilter(start=T0, end=T0 + timedelta(seconds=1)), 10)
        validate_query(AuditFilter(start=T0), 10)
        with pytest.raises(InvalidAuditQuery, match="start must be before end"):
            validate_query(AuditFilter(start=T0, end=T0), 10)
        with pytest.raises(InvalidAuditQuery, match="need a timezone"):
            validate_query(AuditFilter(end=datetime(2026, 1, 1)), 10)  # noqa: DTZ001
        with pytest.raises(InvalidAuditQuery, match="need a timezone"):
            validate_query(AuditFilter(start=datetime(2026, 1, 1)), 10)  # noqa: DTZ001
