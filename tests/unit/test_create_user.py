"""Unit tests for the create-user script logic (vigilia.infra.db.users), over
the in-memory auth store. The password only ever comes from the prompt."""

from __future__ import annotations

import psycopg2.errors
import pytest
from tests.auth_fakes import T0, FakeAuditLog, FakeAuthStore, FakeHasher

from vigilia.domain.audit import USER_CREATED
from vigilia.domain.auth import AuthUnavailable, InvalidNewUser
from vigilia.infra.db import users

GOOD = "a long enough passphrase"


@pytest.fixture
def store():
    return FakeAuthStore(FakeAuditLog())


def prompts(*answers):
    asked, it = [], iter(answers)

    def prompt(label):
        asked.append(label)
        return next(it)

    prompt.asked = asked
    return prompt


def run(store, argv, *answers):
    p = prompts(*answers)
    return users.main(argv, prompt=p, store=store, hasher=FakeHasher()), p


class TestCreateUser:
    def test_creates_user_and_audits_in_one_call(self, store, monkeypatch):
        monkeypatch.setattr(users, "_os_user", lambda: "ops")
        uid = users.create_user(store, FakeHasher(), " Alice ", " Alice Ng ", "", ("auditor", "analyst"), GOOD, T0)
        u = store.users["alice"]
        assert (uid, u.login.user_id, u.display_name, u.email, u.roles) == (1, 1, "Alice Ng", None, ("auditor", "analyst"))
        assert u.login.password_hash == "h:" + GOOD
        (e,) = store.audit.events
        assert (e.action, e.result, e.target, e.occurred_at, e.actor_user_id) == (USER_CREATED, "success", "alice", T0, None)
        assert e.details == {"via": "create_user script", "roles": "analyst,auditor", "os_user": "ops"}

    def test_rules_are_checked_before_hashing(self, store):
        h = FakeHasher()
        h.hash = lambda p: pytest.fail("hashed an invalid user")
        with pytest.raises(InvalidNewUser, match="Unknown role"):
            users.create_user(store, h, "alice", "Alice", None, ("root",), GOOD, T0)
        with pytest.raises(InvalidNewUser, match="at least 12"):
            users.create_user(store, h, "alice", "Alice", None, ("analyst",), "short", T0)
        assert store.users == {}

    def test_os_user_falls_back_to_none(self, monkeypatch):
        monkeypatch.setattr(users.getpass, "getuser", lambda: (_ for _ in ()).throw(OSError("no login")))
        assert users._os_user() is None
        monkeypatch.setattr(users.getpass, "getuser", lambda: "viraj")
        assert users._os_user() == "viraj"


class TestMain:
    def test_success(self, store, capsys):
        code, p = run(store, ["Bob", "--display-name", "Bob B", "--role", "auditor", "--role", "analyst",
                              "--email", "bob@example.com"], GOOD, GOOD)  # fmt: skip
        assert code == 0
        assert p.asked == ["Password: ", "Repeat password: "]
        assert store.users["bob"].email == "bob@example.com"
        assert capsys.readouterr().out.strip() == "Created user bob (id 1) with role(s) analyst, auditor"

    def test_mismatch_creates_nothing(self, store, capsys):
        code, _ = run(store, ["bob", "--display-name", "Bob", "--role", "analyst"], GOOD, GOOD + "x")
        assert code == 2
        assert store.users == {}
        assert "Passwords do not match" in capsys.readouterr().err

    def test_invalid_user_is_exit_2(self, store, capsys):
        store.add_user("bob")
        code, _ = run(store, ["bob", "--display-name", "Bob", "--role", "analyst"], GOOD, GOOD)
        assert code == 2
        assert "error: Username already exists" in capsys.readouterr().err

    def test_missing_tables_is_exit_1_with_the_fix(self, store, monkeypatch, capsys):
        monkeypatch.setattr(store, "known_roles", lambda: (_ for _ in ()).throw(psycopg2.errors.UndefinedTable()))
        code, _ = run(store, ["bob", "--display-name", "Bob", "--role", "analyst"], GOOD, GOOD)
        assert code == 1
        assert "python -m vigilia.infra.db.migrate" in capsys.readouterr().err

    def test_database_down_is_exit_1_with_the_fix(self, store, capsys):
        store.down = True
        code, _ = run(store, ["bob", "--display-name", "Bob", "--role", "analyst"], GOOD, GOOD)
        assert code == 1
        err = capsys.readouterr().err
        assert "Auth store down" in err and "docker compose up -d postgres" in err

    @pytest.mark.parametrize("argv", [["bob", "--role", "analyst"], ["bob", "--display-name", "Bob"], []])
    def test_required_arguments(self, store, argv):
        with pytest.raises(SystemExit) as exc:
            run(store, argv)
        assert exc.value.code == 2

    def test_password_is_not_an_argument(self, store):
        with pytest.raises(SystemExit):
            run(store, ["bob", "--display-name", "Bob", "--role", "analyst", "--password", GOOD])

    def test_defaults_come_from_the_infra_factories(self, store, monkeypatch):
        import vigilia.infra.db as db
        import vigilia.infra.passwords as pw

        monkeypatch.setattr(db, "get_auth_store", lambda: store)
        monkeypatch.setattr(pw, "get_password_hasher", lambda: FakeHasher())
        assert users.main(["bob", "--display-name", "Bob", "--role", "analyst"], prompt=prompts(GOOD, GOOD)) == 0
        assert "bob" in store.users


def test_auth_unavailable_is_the_store_error():
    assert issubclass(AuthUnavailable, Exception)
