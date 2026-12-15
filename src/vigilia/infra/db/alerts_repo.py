from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from itertools import groupby
from typing import Any

import psycopg2
from psycopg2 import sql
from psycopg2.extras import execute_values

from vigilia.domain import alerts
from vigilia.domain.alerts import rules
from vigilia.domain.audit import DetailValue, NewAuditEvent
from vigilia.domain.ledger import TransactionRow

from .audit_repo import append_in
from .ledger_repo import _TX_SELECT, row_to_transaction
from .pool import WritePool

DETECTOR_LOCK = 0x564947414C455254

_ALERT_SELECT = """
    SELECT a.id, a.rule, a.rule_name, a.typology, a.customer_id, a.score,
           a.amount_cents, a.detected_at, a.narrative, a.status, a.assignee,
           c.customer_type,
           ARRAY(SELECT at.tx_id FROM alert_transactions at
                 WHERE at.alert_id = a.id ORDER BY at.position)
    FROM alerts a JOIN customers c ON c.customer_id = a.customer_id
"""
_LEDGER_SCAN = """
    SELECT t.tx_id, t.ts, t.src_account_id, t.dst_account_id, t.amount_cents,
           t.channel, s.customer_id, d.customer_id
    FROM transactions t
    JOIN accounts s ON s.account_id = t.src_account_id
    JOIN accounts d ON d.account_id = t.dst_account_id
"""
_ACCOUNT_SCAN = _LEDGER_SCAN.replace(
    "SELECT t.tx_id", "SELECT endpoint.account_id, endpoint.customer_id, t.tx_id"
) + """
    CROSS JOIN LATERAL (VALUES (s.account_id, s.customer_id), (d.account_id, d.customer_id))
        endpoint (account_id, customer_id)
    WHERE endpoint.customer_id IS NOT NULL AND s.account_id <> d.account_id AND t.currency = 'USD'
    ORDER BY endpoint.account_id, t.ts, t.tx_id
"""


def alert_row(row: tuple) -> alerts.Alert:
    (number, rule, name, typology, customer, score, cents, detected, narrative,
     status, assignee, raw_type, tx_ids) = row
    customer_type = "Individual" if raw_type == "individual" else "Corporate"
    evidence = alerts.Finding(
        rule, name, alerts.Typology(typology), customer, score, cents, tuple(tx_ids), detected, narrative,
    )
    return alerts.Alert(f"ALT-{number:06d}", evidence, f"{customer_type} {customer}", customer_type,
                        alerts.Status(status), assignee)


def alert_number(alert_id: str) -> int | None:
    prefix, _, number = alert_id.partition("-")
    if prefix != "ALT" or not 6 <= len(number) <= 19 or not number.isascii() or not number.isdecimal():
        return None
    parsed = int(number)
    return parsed if 0 < parsed < 2**63 and number == f"{parsed:06d}" else None


def filter_sql(filters: alerts.AlertFilter) -> tuple[sql.Composable, list]:
    clauses = []
    params = []
    for clause, values in (
        ("a.status = ANY(%s)", filters.statuses),
        ("a.severity = ANY(%s)", filters.severities),
        ("a.typology = ANY(%s)", filters.typologies),
    ):
        if values:
            clauses.append(sql.SQL(clause))
            params.append(list(values))
    if filters.customer_id is not None:
        clauses.append(sql.SQL("a.customer_id = %s"))
        params.append(filters.customer_id)
    if filters.unassigned_only:
        clauses.append(sql.SQL("a.assignee IS NULL"))
    return (sql.SQL(" WHERE {}").format(sql.SQL(" AND ").join(clauses)) if clauses else sql.SQL("")), params


class PostgresAlertRepository:
    def __init__(self, pool: WritePool) -> None:
        self._pool = pool

    def list_alerts(self, filters: alerts.AlertFilter, limit: int, offset: int) -> tuple[list[alerts.Alert], int]:
        where, params = filter_sql(filters)
        with self._pool.transaction(alerts.AlertsUnavailable) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("LOCK TABLE customers IN ACCESS SHARE MODE")
            cur.execute(sql.SQL("SELECT count(*) FROM alerts a{}").format(where), params)
            total = cur.fetchone()[0]
            cur.execute(
                sql.SQL("{}{} ORDER BY a.score DESC, a.detected_at DESC, a.id DESC LIMIT %s OFFSET %s").format(
                    sql.SQL(_ALERT_SELECT), where
                ),
                [*params, limit, offset],
            )
            return [alert_row(row) for row in cur.fetchall()], total

    def summary(self) -> alerts.AlertSummary:
        statuses = dict.fromkeys(alerts.Status, 0)
        severities = dict.fromkeys(alerts.Severity, 0)
        typologies = dict.fromkeys(alerts.Typology, 0)
        total = 0
        with self._pool.transaction(alerts.AlertsUnavailable) as cur:
            cur.execute("SELECT status, severity, typology, count(*) FROM alerts GROUP BY 1, 2, 3")
            for status, severity, typology, count in cur.fetchall():
                statuses[status] += count
                severities[severity] += count
                typologies[typology] += count
                total += count
        return alerts.AlertSummary(total, statuses, severities, typologies)

    def detail(self, alert_id: str) -> tuple[alerts.Alert, list[TransactionRow]] | None:
        number = alert_number(alert_id)
        if number is None:
            return None
        with self._pool.transaction(alerts.AlertsUnavailable) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("LOCK TABLE transactions, accounts, customers IN ACCESS SHARE MODE")
            cur.execute(_ALERT_SELECT + " WHERE a.id = %s", (number,))
            row = cur.fetchone()
            if row is None:
                return None
            alert = alert_row(row)
            cur.execute(
                _TX_SELECT + " JOIN alert_transactions at ON at.tx_id = t.tx_id"
                " WHERE at.alert_id = %s ORDER BY at.position",
                (number,),
            )
            return alert, [row_to_transaction(tx, focus_customer=alert.finding.customer_id) for tx in cur.fetchall()]

    def patch(self, alert_id: str, patch: alerts.AlertPatch, audit: NewAuditEvent) -> alerts.Alert | None:
        number = alert_number(alert_id)
        if number is None:
            return None
        with self._pool.transaction(alerts.AlertsUnavailable) as cur:
            cur.execute("LOCK TABLE customers IN ACCESS SHARE MODE")
            cur.execute(_ALERT_SELECT + " WHERE a.id = %s FOR UPDATE OF a", (number,))
            row = cur.fetchone()
            if row is None:
                return None
            old = alert_row(row)
            status = patch.status if patch.status is not None else old.status
            assignee = patch.assignee if patch.set_assignee else old.assignee
            changes: dict[str, DetailValue] = {}
            if status != old.status:
                changes.update(status_from=old.status.value, status_to=status.value)
            if assignee != old.assignee:
                changes.update(assignee_from=old.assignee, assignee_to=assignee)
            if changes:
                cur.execute("UPDATE alerts SET status = %s, assignee = %s WHERE id = %s", (status, assignee, number))
            if patch.note is not None:
                changes["note"] = patch.note
            if changes:
                append_in(cur, replace(audit, details=changes))
            return replace(old, status=status, assignee=assignee)


def scan(conn: Any, query: str) -> Iterator[tuple]:
    with conn.cursor(name="alert_detector_scan") as cur:
        cur.itersize = 10_000
        cur.execute(query)
        yield from cur


def strongest(findings: Sequence[Iterator[alerts.Finding]]) -> Iterator[alerts.Finding]:
    for candidates in findings:
        best = max(candidates, key=lambda item: item.rank, default=None)
        if best is not None:
            yield best


def detector_findings(conn: Any, progress: Callable[[str], None]) -> Iterator[alerts.Finding]:
    progress("Cash structuring")
    rows = scan(conn, _LEDGER_SCAN + """
        WHERE t.channel = 'cash_deposit' AND t.currency = 'USD' AND d.customer_id IS NOT NULL
        ORDER BY d.customer_id, t.ts, t.tx_id
    """)
    for customer, group in groupby(rows, key=lambda row: row[7]):
        yield from strongest((rules.structuring_cash(customer, (alerts.Transaction(*row) for row in group)),))

    progress("Account flows")
    for (account, customer), group in groupby(scan(conn, _ACCOUNT_SCAN), key=lambda row: row[:2]):
        transactions = [alerts.Transaction(*row[2:]) for row in group]
        yield from strongest((
            rules.rapid_pass_through(account, customer, transactions),
            rules.fan_in(account, customer, transactions),
            rules.fan_out(account, customer, transactions),
        ))

    progress("Internal cycles")
    rows = scan(conn, _LEDGER_SCAN + """
        WHERE s.is_internal AND d.is_internal AND t.currency = 'USD'
        ORDER BY t.ts, t.tx_id
    """)
    yield from rules.cycle(alerts.Transaction(*row) for row in rows)

    progress("Large cash")
    rows = scan(conn, _LEDGER_SCAN + """
        WHERE t.channel IN ('cash_deposit', 'cash_withdrawal') AND t.currency = 'USD'
    """)
    yield from rules.large_cash(alerts.Transaction(*row) for row in rows)


def fingerprint(finding: alerts.Finding) -> str:
    evidence = ",".join(str(tx_id) for tx_id in sorted(finding.transaction_ids))
    return sha256(f"{finding.rule}:{finding.customer_id}:{evidence}".encode()).hexdigest()


def save_findings(cur: Any, findings: Sequence[alerts.Finding]) -> Counter[str]:
    keyed = {fingerprint(item): item for item in findings}
    cur.execute("DELETE FROM alerts WHERE status = 'new' AND NOT (fingerprint = ANY(%s))", (list(keyed),))
    if keyed:
        rows = [
            (key, item.rule, item.rule_name, item.typology, item.severity, item.score, item.customer_id,
             item.amount_cents, item.detected_at, item.due_at, item.narrative)
            for key, item in keyed.items()
        ]
        inserted = execute_values(
            cur,
            """
            INSERT INTO alerts (fingerprint, rule, rule_name, typology, severity, score, customer_id,
                                amount_cents, detected_at, due_at, narrative)
            VALUES %s
            ON CONFLICT (fingerprint) DO UPDATE SET
                rule_name = EXCLUDED.rule_name, typology = EXCLUDED.typology,
                severity = EXCLUDED.severity, score = EXCLUDED.score, amount_cents = EXCLUDED.amount_cents,
                detected_at = EXCLUDED.detected_at, due_at = EXCLUDED.due_at, narrative = EXCLUDED.narrative
            WHERE alerts.status = 'new'
            AND (alerts.rule_name, alerts.typology, alerts.severity, alerts.score, alerts.amount_cents,
                 alerts.detected_at, alerts.due_at, alerts.narrative)
                IS DISTINCT FROM
                (EXCLUDED.rule_name, EXCLUDED.typology, EXCLUDED.severity, EXCLUDED.score,
                 EXCLUDED.amount_cents, EXCLUDED.detected_at, EXCLUDED.due_at, EXCLUDED.narrative)
            RETURNING id, fingerprint
            """,
            rows, fetch=True,
        )
        links = [(number, tx_id, pos) for number, key in inserted
                 for pos, tx_id in enumerate(keyed[key].transaction_ids)]
        if links:
            execute_values(cur, "INSERT INTO alert_transactions (alert_id, tx_id, position) VALUES %s"
                           " ON CONFLICT DO NOTHING", links)
    return Counter(item.rule for item in keyed.values())


def run_detection(
    dsn: str,
    select: Callable[[Iterator[alerts.Finding]], Sequence[alerts.Finding]],
    progress: Callable[[str], None],
) -> Counter[str]:
    from .loader import LOCK_KEY

    with closing(psycopg2.connect(dsn, connect_timeout=5, options="-c timezone=UTC")) as conn, conn:
        with conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (DETECTOR_LOCK,))
            selected = select(detector_findings(conn, progress))
            progress("Saving alerts")
            return save_findings(cur, selected)
