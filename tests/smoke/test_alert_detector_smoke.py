import runpy
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from vigilia.domain.alerts import Transaction
from vigilia.domain.alerts.rules import large_cash
from vigilia.infra.db import alerts_repo, migrate

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "run_detector.py"


def test_cli_refresh_smoke(monkeypatch, capsys):
    calls = []
    now = datetime(2026, 3, 1, tzinfo=UTC)

    def fake_run(dsn, select, progress):
        calls.append(("refresh", dsn))
        for stage in range(5):
            progress(f"Stage {stage + 1}")
        candidates = large_cash(
            Transaction(i, now, 90, 1, 1_000_000 + i, "cash_deposit", None, 1) for i in range(502)
        )
        selected = select(candidates)
        assert len(selected) == 500
        assert selected[0].transaction_ids == (501,)
        assert selected[-1].transaction_ids == (2,)
        return Counter(item.rule for item in selected)

    monkeypatch.setenv("DATABASE_URL", "postgresql://localhost/unused")
    monkeypatch.setattr(migrate, "upgrade_to_head", lambda dsn: calls.append(("migrate", dsn)))
    monkeypatch.setattr(alerts_repo, "run_detection", fake_run)
    runpy.run_path(str(SCRIPT), run_name="__main__")
    assert calls == [("migrate", "postgresql://localhost/unused"), ("refresh", "postgresql://localhost/unused")]
    output = capsys.readouterr().out
    assert "5/5 (100%)" in output
    assert "large_cash: 500" in output and "cycle: 0" in output
    assert "Total selected: 500" in output
