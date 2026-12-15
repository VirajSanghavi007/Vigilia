from collections.abc import Sequence
from dataclasses import replace

from vigilia.domain.audit import NewAuditEvent
from vigilia.domain.governance import (
    DetectionRule,
    DuplicateRule,
    GovernanceUnavailable,
    ReportPatch,
    RuleDraft,
    RulePatch,
    SarReport,
    draft_evidence,
    report_id,
    update_report,
)

from .alerts_repo import alert_number
from .audit_repo import append_in
from .pool import WritePool

_RULE_COLUMNS = "key, name, typology, severity, description, status, created_by, created_at, updated_at"
_RULE_SELECT = f"""
    SELECT {_RULE_COLUMNS}, counts.alert_count, counts.open_alert_count
    FROM detection_rules r
    CROSS JOIN LATERAL (
        SELECT count(*) AS alert_count, count(*) FILTER (WHERE status <> 'closed') AS open_alert_count
        FROM alerts a WHERE a.rule = r.key
    ) counts
"""
_REPORT_COLUMNS = "id, title, status, alert_ids, customer_id, narrative, created_by, created_at, filed_at"


def _report(row: tuple) -> SarReport:
    return SarReport(*row[:3], tuple(row[3]), *row[4:])


class PostgresGovernanceStore:
    def __init__(self, pool: WritePool) -> None:
        self._pool = pool

    def list_rules(self) -> list[DetectionRule]:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(_RULE_SELECT + " ORDER BY r.key")
            return [DetectionRule(*row) for row in cur.fetchall()]

    def get_rule(self, key: str) -> DetectionRule | None:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(_RULE_SELECT + " WHERE r.key = %s", (key,))
            row = cur.fetchone()
            return DetectionRule(*row) if row else None

    def create_rule(self, draft: RuleDraft, event: NewAuditEvent) -> DetectionRule:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(f"""
                INSERT INTO detection_rules ({_RULE_COLUMNS})
                VALUES (%s, %s, %s, %s, %s, 'testing', %s, %s, %s)
                ON CONFLICT (key) DO NOTHING RETURNING {_RULE_COLUMNS}
            """, (draft.key, draft.name, draft.typology, draft.severity, draft.description,
                  event.actor_username, event.occurred_at, event.occurred_at))
            row = cur.fetchone()
            if row is None:
                raise DuplicateRule("A rule with that key already exists.")
            append_in(cur, replace(event, target=draft.key, details={"status": "testing"}))
            return DetectionRule(*row)

    def patch_rule(self, key: str, patch: RulePatch, event: NewAuditEvent) -> DetectionRule | None:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(_RULE_SELECT + " WHERE r.key = %s FOR UPDATE OF r", (key,))
            row = cur.fetchone()
            if row is None:
                return None
            old = DetectionRule(*row)
            status = patch.status if patch.status is not None else old.status
            description = patch.description if patch.description is not None else old.description
            cur.execute("UPDATE detection_rules SET status = %s, description = %s, updated_at = %s WHERE key = %s",
                        (status, description, event.occurred_at, key))
            append_in(cur, replace(event, target=key, details={
                "status_from": old.status, "status_to": status, "description_changed": description != old.description,
            }))
            return replace(old, status=status, description=description, updated_at=event.occurred_at)

    def list_reports(self) -> list[SarReport]:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(f"SELECT {_REPORT_COLUMNS} FROM sar_reports ORDER BY created_at DESC, id DESC")
            return [_report(row) for row in cur.fetchall()]

    def get_report(self, id_: str) -> SarReport | None:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(f"SELECT {_REPORT_COLUMNS} FROM sar_reports WHERE id = %s", (id_,))
            row = cur.fetchone()
            return _report(row) if row else None

    def create_report(self, title: str, alert_ids: Sequence[str], event: NewAuditEvent) -> SarReport:
        numbers = [number for id_ in alert_ids if (number := alert_number(id_)) is not None]
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute("SELECT id, customer_id, narrative FROM alerts WHERE id = ANY(%s::bigint[]) FOR SHARE", (numbers,))
            evidence = {f"ALT-{n:06d}": (customer, narrative) for n, customer, narrative in cur.fetchall()}
            ids, customer, narrative = draft_evidence(alert_ids, evidence)
            cur.execute("SELECT nextval('sar_report_number')")
            id_ = report_id(event.occurred_at, cur.fetchone()[0])
            cur.execute(f"""
                INSERT INTO sar_reports ({_REPORT_COLUMNS})
                VALUES (%s, %s, 'draft', %s, %s, %s, %s, %s, NULL) RETURNING {_REPORT_COLUMNS}
            """, (id_, title, list(ids), customer, narrative, event.actor_username, event.occurred_at))
            row = cur.fetchone()
            append_in(cur, replace(event, target=id_, details={"alert_count": len(ids), "status": "draft"}))
            return _report(row)

    def patch_report(self, id_: str, patch: ReportPatch, event: NewAuditEvent) -> SarReport | None:
        with self._pool.transaction(GovernanceUnavailable) as cur:
            cur.execute(f"SELECT {_REPORT_COLUMNS} FROM sar_reports WHERE id = %s FOR UPDATE", (id_,))
            row = cur.fetchone()
            if row is None:
                return None
            old = _report(row)
            updated = update_report(old, patch, event.occurred_at)
            cur.execute("UPDATE sar_reports SET title = %s, status = %s, narrative = %s, filed_at = %s WHERE id = %s",
                        (updated.title, updated.status, updated.narrative, updated.filed_at, id_))
            append_in(cur, replace(event, target=id_, details={
                "status_from": old.status, "status_to": updated.status,
                "title_changed": old.title != updated.title, "narrative_changed": old.narrative != updated.narrative,
            }))
            return updated
