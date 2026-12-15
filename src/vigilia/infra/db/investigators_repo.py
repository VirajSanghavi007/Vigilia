from datetime import datetime, timedelta

from vigilia.domain.alerts import AlertsUnavailable
from vigilia.domain.auth import ALERTS_WRITE
from vigilia.domain.investigators import InvestigatorSummary, InvestigatorsWorkload

from .analytics_repo import utc_midnight
from .pool import WritePool

_WORKLOAD_SQL = """
    SELECT u.user_id,
           u.username,
           u.display_name,
           ARRAY(
               SELECT ur.role
               FROM user_roles ur
               WHERE ur.user_id = u.user_id
               ORDER BY ur.role
           ) AS roles,
           count(a.id) FILTER (WHERE a.status <> 'closed') AS open_alerts,
           count(a.id) FILTER (WHERE a.status <> 'closed' AND a.due_at < %s) AS breached_slas,
           count(a.id) FILTER (WHERE a.status = 'closed') AS closed_alerts
    FROM users u
    LEFT JOIN alerts a ON a.assignee = u.username
    WHERE NOT u.disabled
      AND EXISTS (
          SELECT 1
          FROM user_roles ur
          JOIN role_permissions rp ON rp.role = ur.role
          WHERE ur.user_id = u.user_id AND rp.permission = %s
      )
    GROUP BY u.user_id, u.username, u.display_name
    ORDER BY u.display_name, u.username
"""


class PostgresInvestigatorRepository:
    def __init__(self, pool: WritePool) -> None:
        self._pool = pool

    def workload(self, now: datetime) -> InvestigatorsWorkload:
        with self._pool.transaction(AlertsUnavailable) as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cur.execute("SELECT max(day) FROM tx_daily_rollup")
            last_day = cur.fetchone()[0]
            sla_cutoff = utc_midnight(last_day + timedelta(days=1)) if last_day is not None else now
            cur.execute(_WORKLOAD_SQL, (sla_cutoff, ALERTS_WRITE))
            items = tuple(
                InvestigatorSummary(
                    user_id=row[0],
                    username=row[1],
                    display_name=row[2],
                    roles=tuple(row[3]),
                    open_alerts=row[4],
                    breached_slas=row[5],
                    closed_alerts=row[6],
                )
                for row in cur.fetchall()
            )
            cur.execute("SELECT count(*) FROM alerts WHERE status <> 'closed' AND assignee IS NULL")
            unassigned_open_alerts = cur.fetchone()[0]
        return InvestigatorsWorkload(items=items, unassigned_open_alerts=unassigned_open_alerts)
