"""Create a dashboard user. There is no default account and no sign-up page:
every user is made here, by someone with access to the database.

    python scripts/create_user.py alice --display-name "Alice Ng" --role analyst
    python scripts/create_user.py bob --display-name "Bob" --role auditor --email bob@example.com

The password is asked for twice at a hidden prompt, never taken as an
argument (it would land in shell history and the process list). The new
user and an audit row (user.created) are written in one transaction.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Callable
from datetime import UTC, datetime

import psycopg2.errors

from vigilia.domain.audit import USER_CREATED, NewAuditEvent
from vigilia.domain.auth import (
    AuthStore,
    AuthUnavailable,
    InvalidNewUser,
    NewUser,
    PasswordHasher,
    validate_new_user,
)


def _os_user() -> str | None:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 (no login name in some containers)
        return None


def create_user(
    store: AuthStore,
    hasher: PasswordHasher,
    username: str,
    display_name: str,
    email: str | None,
    roles: tuple[str, ...],
    password: str,
    now: datetime,
) -> int:
    username = username.strip().lower()
    validate_new_user(username, display_name, password, roles, store.known_roles())
    user = NewUser(username, display_name.strip(), email or None, roles, hasher.hash(password))
    audit = NewAuditEvent(
        occurred_at=now, action=USER_CREATED, result="success", target=username,
        details={"via": "create_user script", "roles": ",".join(sorted(roles)), "os_user": _os_user()},
    )  # fmt: skip
    return store.create_user(user, audit)


def main(
    argv: list[str] | None = None,
    prompt: Callable[[str], str] = getpass.getpass,
    store: AuthStore | None = None,
    hasher: PasswordHasher | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("username")
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--email")
    parser.add_argument("--role", action="append", required=True, help="repeat for several roles (analyst, auditor)")
    args = parser.parse_args(argv)

    if store is None:
        from vigilia.infra.db import get_auth_store

        store = get_auth_store()
    if hasher is None:
        from vigilia.infra.passwords import get_password_hasher

        hasher = get_password_hasher()

    password = prompt("Password: ")
    if prompt("Repeat password: ") != password:
        print("error: Passwords do not match", file=sys.stderr)
        return 2
    try:
        user_id = create_user(
            store, hasher, args.username, args.display_name, args.email, tuple(args.role), password, datetime.now(UTC)
        )
    except InvalidNewUser as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except psycopg2.errors.UndefinedTable:
        print("error: The auth tables do not exist yet. Run `python -m vigilia.infra.db.migrate` first.", file=sys.stderr)
        return 1
    except AuthUnavailable as exc:
        print(f"error: {exc}\nIf Postgres is not running, start it with `docker compose up -d postgres`.", file=sys.stderr)
        return 1
    print(f"Created user {args.username.strip().lower()} (id {user_id}) with role(s) {', '.join(sorted(args.role))}")
    return 0
