"""Unit tests for the Parquet -> Postgres ledger loader helpers and rollup SQL (no database)."""

from __future__ import annotations

import json
from datetime import date, datetime

import psycopg2
import pyarrow as pa
import pytest

from vigilia.infra.db import loader, rollups


class FakeCursor:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.executed: list[tuple[str, object]] = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        out, self.rows = self.rows, []
        return out


class TestRollupStatements:
    def test_formats_source_table(self):
        daily, customer = rollups.rollup_statements("tx_stage")
        assert "FROM tx_stage t" in daily and "INSERT INTO tx_daily_rollup" in daily
        assert customer.count("FROM tx_stage t") == 2 and "INSERT INTO customer_activity" in customer
        assert "{src}" not in daily + customer

    @pytest.mark.parametrize("name", ["x; drop table customers", "Tx", "1tx", "tx stage", "", "tx-stage", "tx\n"])
    def test_rejects_non_identifiers(self, name):
        with pytest.raises(ValueError, match="plain table name"):
            rollups.rollup_statements(name)

    def test_upserts_accumulate_and_lock_in_key_order(self):
        daily, customer = rollups.rollup_statements("s")
        assert "tx_count     = r.tx_count + EXCLUDED.tx_count" in daily
        assert "volume_cents = r.volume_cents + EXCLUDED.volume_cents" in daily
        assert "LEAST(r.first_ts, EXCLUDED.first_ts)" in daily and "GREATEST(r.last_ts, EXCLUDED.last_ts)" in daily
        assert "ORDER BY 1, 2, 3, 4" in daily and "ORDER BY customer_id" in customer
        # UNION (not UNION ALL): an internal tx between two accounts of one customer counts once
        assert "UNION\n" in customer and "UNION ALL" not in customer
        assert "tx_count   = a.tx_count + EXCLUDED.tx_count" in customer

    def test_apply_runs_both(self):
        cur = FakeCursor()
        rollups.apply_rollups(cur, "tx_stage")
        assert [sql for sql, _ in cur.executed] == rollups.rollup_statements("tx_stage")


class TestHelpers:
    def test_read_identity(self, tmp_path):
        (tmp_path / "manifest.json").write_text(
            json.dumps({"config_fingerprint": "abc", "seed": 7, "generator_version": 3})
        )
        ident = loader.read_identity(tmp_path)
        assert ident == loader.DatasetIdentity(dataset="abc-seed7", generator_version="3")

    def test_csv_buffer_decodes_dictionaries_dates_and_nulls(self):
        table = pa.table({
            "customer_id": pa.array([1, 2], pa.int64()),
            "risk_tier": pa.array(["low", "high"]).dictionary_encode(),
            "onboard_date": pa.array([datetime(2024, 1, 2), None], pa.timestamp("us")),
            "extra": pa.array(["ignored", "ignored"]),
        })  # fmt: skip
        out = loader.to_csv_buffer(table, ["onboard_date", "customer_id", "risk_tier"]).read().decode()
        assert out.splitlines() == ["2024-01-02,1,\"low\"", ",2,\"high\""]

    def test_copy_table(self):
        class Cur:
            def copy_expert(self, sql, buf):
                self.sql, self.data = sql, buf.read()

        cur = Cur()
        loader.copy_table(cur, "accounts", pa.table({"a": [1], "b": [date(2024, 1, 1)]}), ["b", "a"])
        assert cur.sql == "COPY accounts (b, a) FROM STDIN WITH (FORMAT csv)"
        assert cur.data == b"2024-01-01,1\n"

    def test_loaded_state(self):
        cur = FakeCursor([("reference", "d1"), ("transactions/a", "d1"), ("transactions/b", "d2")])
        shards, datasets = loader.loaded_state(cur)
        assert shards == {"reference", "transactions/a", "transactions/b"} and datasets == {"d1", "d2"}

    def test_record_shard(self):
        cur = FakeCursor()
        loader.record_shard(cur, "transactions/x", loader.DatasetIdentity("d", "1"), 5)
        assert cur.executed[0][1] == ("transactions/x", "d", "1", 5)

    @pytest.mark.parametrize(("row", "expected"), [((True,), True), ((False,), False), (None, False)])
    def test_needs_vacuum(self, row, expected):
        cur = FakeCursor([row] if row is not None else [])
        assert loader.needs_vacuum(cur) is expected
        assert "relname = 'transactions'" in cur.executed[0][0]

    def test_format_progress(self):
        line = loader.format_progress(250, 1000, 10.0, 1, 4)
        assert line == "250/1,000 rows (25.0%), shard 1/4 - elapsed 10s, eta 30s"

    def test_format_progress_edges(self):
        assert "eta nans" in loader.format_progress(0, 10, 1.0, 0, 1)
        assert "(100.0%)" in loader.format_progress(0, 0, 1.0, 0, 0)

    def test_replace_wipes_rollups_too(self):
        assert {"tx_daily_rollup", "customer_activity", "transactions", "ledger_loads"} <= set(loader.LEDGER_TABLES)
        # rollups reference customers, so they must come first in the TRUNCATE list
        assert loader.LEDGER_TABLES.index("customer_activity") < loader.LEDGER_TABLES.index("customers")


class TestMain:
    def test_ok(self, monkeypatch, tmp_path):
        seen = {}
        monkeypatch.setattr(loader, "load", lambda data, replace, workers: seen.update(d=data, r=replace, w=workers))
        assert loader.main(["--data", str(tmp_path), "--replace", "--workers", "3"]) == 0
        assert seen == {"d": tmp_path, "r": True, "w": 3}

    def test_mismatch(self, monkeypatch, capsys, tmp_path):
        def boom(*a, **k):
            raise loader.DatasetMismatch("holds other")

        monkeypatch.setattr(loader, "load", boom)
        assert loader.main(["--data", str(tmp_path)]) == 2
        assert "holds other" in capsys.readouterr().err

    def test_operational_error(self, monkeypatch, capsys, tmp_path):
        def boom(*a, **k):
            raise psycopg2.OperationalError("could not resize shared memory segment\n")

        monkeypatch.setattr(loader, "load", boom)
        assert loader.main(["--data", str(tmp_path)]) == 1
        err = capsys.readouterr().err
        assert "Postgres operation failed: could not resize shared memory segment" in err
        assert "docker compose up -d postgres" in err
