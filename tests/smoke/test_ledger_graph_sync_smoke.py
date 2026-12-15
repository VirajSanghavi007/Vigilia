import sys
from datetime import date
from unittest.mock import Mock

from scripts import sync_ledger_to_memgraph

from vigilia.domain.graph.ledger import SyncResult


def test_cli_runs_sync_and_prints_window(monkeypatch, capsys):
    store = Mock()
    store.run.return_value = SyncResult(1, 0, 9, date(2025, 1, 1), date(2025, 4, 1))
    factory = Mock(return_value=store)
    monkeypatch.setattr(sync_ledger_to_memgraph, "MemgraphLedger", factory)
    monkeypatch.setattr(sys, "argv", ["sync_ledger_to_memgraph.py", "--uri", "bolt://test"])
    sync_ledger_to_memgraph.main()
    assert store.run.call_args.args[0] == 90
    assert factory.call_args.args[1] == "bolt://test"
    store.close.assert_called_once()
    assert "watermark 9, UTC window [2025-01-01, 2025-04-01)" in capsys.readouterr().out
