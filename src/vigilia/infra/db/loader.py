"""Load a generated synthetic bank dataset (Parquet) into the Postgres ledger.

    python -m vigilia.infra.db.loader --data data/synthetic/dev-7 [--replace] [--workers 8]

What is loaded: customers, accounts and transactions only. labels/ and
truth/ are evaluation and training inputs and never enter the app database.

Resumable: customers+accounts load as one unit, and each monthly transaction
shard loads in its own transaction together with its ledger_loads row, so an
interrupted run leaves only whole shards behind and a rerun skips them.

Safe against mixing datasets: ledger_loads records which dataset
(config_fingerprint + seed) is loaded. Loading a different one is refused
unless --replace, which TRUNCATEs the ledger first.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

import psycopg2
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from .config import database_url
from .migrate import upgrade_to_head
from .rollups import apply_rollups

REFERENCE_SHARD = "reference:customers+accounts"
# Arbitrary constant key: only one loader may run against a database at once.
LOCK_KEY = 0x56494749  # "VIGI"

CUSTOMER_COLUMNS = [
    "customer_id", "customer_type", "business_unit", "industry", "income_band",
    "onboard_date", "close_date", "home_branch", "risk_tier",
]  # fmt: skip
ACCOUNT_COLUMNS = ["account_id", "customer_id", "is_internal", "account_type", "country", "opened_date"]
TRANSACTION_COLUMNS = ["tx_id", "ts", "src_account_id", "dst_account_id", "amount_cents", "currency", "channel"]
DATE_COLUMNS = {"onboard_date", "close_date", "opened_date"}
STAGE_TABLE = "tx_stage"
# Everything --replace wipes: the ledger, its rollups and the load record.
LEDGER_TABLES = (
    "tx_daily_rollup", "customer_activity", "transactions", "accounts", "customers", "ledger_loads",
)  # fmt: skip


class DatasetMismatch(RuntimeError):
    """The database already holds a different generated dataset."""


@dataclass(frozen=True)
class DatasetIdentity:
    dataset: str
    generator_version: str


def read_identity(data_dir: Path) -> DatasetIdentity:
    manifest = json.loads((data_dir / "manifest.json").read_text())
    return DatasetIdentity(
        dataset=f"{manifest['config_fingerprint']}-seed{manifest['seed']}",
        generator_version=str(manifest["generator_version"]),
    )


def to_csv_buffer(table: pa.Table, columns: list[str]) -> io.BytesIO:
    """Arrow table -> CSV bytes in COPY column order.

    Dictionary columns are decoded, date-like timestamps become dates; nulls
    are written as empty unquoted fields, which COPY ... CSV reads as NULL.
    """
    arrays = []
    for name in columns:
        col = table.column(name)
        if pa.types.is_dictionary(col.type):
            col = col.cast(col.type.value_type)
        if name in DATE_COLUMNS and pa.types.is_timestamp(col.type):
            col = col.cast(pa.date32())
        arrays.append(col)
    buf = io.BytesIO()
    pacsv.write_csv(
        pa.table(arrays, names=columns), buf, write_options=pacsv.WriteOptions(include_header=False)
    )
    buf.seek(0)
    return buf


def copy_table(cur, table_name: str, table: pa.Table, columns: list[str]) -> None:
    cur.copy_expert(
        f"COPY {table_name} ({', '.join(columns)}) FROM STDIN WITH (FORMAT csv)",
        to_csv_buffer(table, columns),
    )


def loaded_state(cur) -> tuple[set[str], set[str]]:
    cur.execute("SELECT shard, dataset FROM ledger_loads")
    rows = cur.fetchall()
    return {r[0] for r in rows}, {r[1] for r in rows}


def record_shard(cur, shard: str, ident: DatasetIdentity, rows: int) -> None:
    cur.execute(
        "INSERT INTO ledger_loads (shard, dataset, generator_version, rows) VALUES (%s, %s, %s, %s)",
        (shard, ident.dataset, ident.generator_version, rows),
    )


def needs_vacuum(cur) -> bool:
    """True if the transactions table has never had a manual VACUUM."""
    cur.execute("SELECT last_vacuum IS NULL FROM pg_stat_user_tables WHERE relname = 'transactions'")
    row = cur.fetchone()
    return bool(row and row[0])


def format_progress(done_rows: int, total_rows: int, elapsed: float, shards_done: int, shards_total: int) -> str:
    pct = 100.0 * done_rows / total_rows if total_rows else 100.0
    eta = elapsed / done_rows * (total_rows - done_rows) if done_rows else float("nan")
    return (
        f"{done_rows:,}/{total_rows:,} rows ({pct:.1f}%), shard {shards_done}/{shards_total}"
        f" - elapsed {elapsed:.0f}s, eta {eta:.0f}s"
    )


def _load_transaction_shard(url: str, path: Path, ident: DatasetIdentity) -> int:
    table = pq.read_table(path, columns=TRANSACTION_COLUMNS)
    conn = psycopg2.connect(url, connect_timeout=10)
    try:
        # One transaction: the shard's rows, its rollup deltas and its
        # ledger_loads row commit together, so the rollups always match the
        # ledger and an interrupted shard leaves nothing behind.
        with conn, conn.cursor() as cur:
            cur.execute(
                f"CREATE TEMP TABLE {STAGE_TABLE} (LIKE transactions INCLUDING DEFAULTS) ON COMMIT DROP"
            )  # nosec B608 (constant name)
            copy_table(cur, STAGE_TABLE, table, TRANSACTION_COLUMNS)
            cur.execute(f"INSERT INTO transactions SELECT * FROM {STAGE_TABLE}")  # nosec B608
            apply_rollups(cur, STAGE_TABLE)
            record_shard(cur, f"transactions/{path.name}", ident, table.num_rows)
    finally:
        conn.close()
    return table.num_rows


def load(
    data_dir: Path,
    url: str | None = None,
    replace: bool = False,
    workers: int = 8,
    log: Callable[[str], None] = lambda m: print(m, flush=True),
) -> dict:
    url = url or database_url()
    data_dir = Path(data_dir)
    ident = read_identity(data_dir)
    shard_paths = sorted((data_dir / "transactions").glob("*.parquet"))
    if not shard_paths:
        raise FileNotFoundError(f"No transaction shards under {data_dir / 'transactions'}")

    upgrade_to_head(url)
    conn = psycopg2.connect(url, connect_timeout=10)
    conn.autocommit = True
    try:
        cur = conn.cursor()
        cur.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,))
        if not cur.fetchone()[0]:
            raise RuntimeError("Another ledger load is running against this database")

        shards, datasets = loaded_state(cur)
        if datasets - {ident.dataset} or (replace and shards):
            if not replace:
                raise DatasetMismatch(
                    f"Database holds dataset {sorted(datasets)}, not {ident.dataset}. "
                    "Rerun with --replace to wipe the ledger and load this one."
                )
            log(f"--replace: truncating ledger (had {sorted(datasets)})")
            cur.execute(f"TRUNCATE {', '.join(LEDGER_TABLES)}")  # nosec B608 (constant names)
            shards = set()

        t0 = time.perf_counter()
        if REFERENCE_SHARD not in shards:
            customers = pq.read_table(data_dir / "customers.parquet", columns=CUSTOMER_COLUMNS)
            accounts = pq.read_table(data_dir / "accounts.parquet", columns=ACCOUNT_COLUMNS)
            with conn.cursor() as c2:
                c2.execute("BEGIN")
                try:
                    copy_table(c2, "customers", customers, CUSTOMER_COLUMNS)
                    copy_table(c2, "accounts", accounts, ACCOUNT_COLUMNS)
                    record_shard(c2, REFERENCE_SHARD, ident, customers.num_rows + accounts.num_rows)
                    c2.execute("COMMIT")
                except BaseException:
                    c2.execute("ROLLBACK")
                    raise
            log(f"customers {customers.num_rows:,}, accounts {accounts.num_rows:,} loaded")
        else:
            log("customers + accounts already loaded, skipping")

        todo = [p for p in shard_paths if f"transactions/{p.name}" not in shards]
        total_rows = sum(pq.ParquetFile(p).metadata.num_rows for p in todo)
        log(f"{len(shard_paths) - len(todo)} of {len(shard_paths)} transaction shards already loaded; "
            f"{len(todo)} to go ({total_rows:,} rows, {workers} workers)")  # fmt: skip

        t_tx = time.perf_counter()
        done_rows = 0
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(_load_transaction_shard, url, p, ident) for p in todo]
            for i, fut in enumerate(as_completed(futures), 1):
                done_rows += fut.result()
                log(format_progress(done_rows, total_rows, time.perf_counter() - t_tx, i, len(todo)))
        tx_seconds = time.perf_counter() - t_tx

        if todo or REFERENCE_SHARD not in shards or needs_vacuum(cur):
            # VACUUM sets the visibility map (index-only scans for the
            # per-customer counts); ANALYZE gives the planner real stats.
            # needs_vacuum covers a previous run that loaded every shard but
            # died before this step.
            log("VACUUM ANALYZE ...")
            for table in ("customers", "accounts", "transactions", "tx_daily_rollup", "customer_activity"):
                cur.execute(f"VACUUM ANALYZE {table}")  # nosec B608 (fixed table names)
        cur.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    finally:
        conn.close()

    total_seconds = time.perf_counter() - t0
    result = {
        "dataset": ident.dataset,
        "transaction_rows_loaded": done_rows,
        "transaction_seconds": round(tx_seconds, 2),
        "rows_per_second": round(done_rows / tx_seconds) if done_rows and tx_seconds else None,
        "total_seconds": round(total_seconds, 2),
    }
    log(f"done: {result}")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data", type=Path, required=True, help="generated dataset directory (has manifest.json)")
    parser.add_argument("--replace", action="store_true", help="wipe the ledger before loading")
    parser.add_argument("--workers", type=int, default=8, help="parallel transaction-shard loaders")
    args = parser.parse_args(argv)
    try:
        load(args.data, replace=args.replace, workers=args.workers)
    except DatasetMismatch as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except psycopg2.OperationalError as exc:
        print(
            f"error: Postgres operation failed: {str(exc).strip()}\n"
            "If Postgres is not running, start it with `docker compose up -d postgres`.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
