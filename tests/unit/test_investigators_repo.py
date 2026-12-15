from datetime import UTC, date, datetime
from unittest.mock import MagicMock, call

import pytest

from vigilia.domain.auth import ALERTS_WRITE
from vigilia.domain.investigators import InvestigatorSummary, InvestigatorsWorkload
from vigilia.infra.db.investigators_repo import PostgresInvestigatorRepository

NOW = datetime(2026, 3, 4, 12, 0, tzinfo=UTC)


@pytest.fixture
def repo():
    pool = MagicMock()
    return PostgresInvestigatorRepository(pool), pool.transaction.return_value.__enter__.return_value


def test_workload_uses_rollup_last_day_for_sla_cutoff(repo):
    store, cur = repo
    cur.fetchone.side_effect = [(date(2026, 1, 1),), (4,)]
    cur.fetchall.return_value = [(1, "amina", "Amina Patel", ["analyst"], 3, 1, 2)]
    result = store.workload(NOW)
    assert result == InvestigatorsWorkload(
        items=(
            InvestigatorSummary(
                user_id=1,
                username="amina",
                display_name="Amina Patel",
                roles=("analyst",),
                open_alerts=3,
                breached_slas=1,
                closed_alerts=2,
            ),
        ),
        unassigned_open_alerts=4,
    )
    assert cur.execute.call_args_list[0] == call("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    assert cur.execute.call_args_list[1] == call("SELECT max(day) FROM tx_daily_rollup")
    sql, params = cur.execute.call_args_list[2].args
    assert "NOT u.disabled" in sql
    assert "rp.permission = %s" in sql
    assert params == (datetime(2026, 1, 2, 0, 0, tzinfo=UTC), ALERTS_WRITE)


def test_workload_falls_back_to_now_when_rollup_empty(repo):
    store, cur = repo
    cur.fetchone.side_effect = [(None,), (0,)]
    cur.fetchall.return_value = []
    result = store.workload(NOW)
    assert result == InvestigatorsWorkload(items=(), unassigned_open_alerts=0)
    _, params = cur.execute.call_args_list[2].args
    assert params == (NOW, ALERTS_WRITE)
