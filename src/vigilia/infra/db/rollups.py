"""Incremental maintenance of the ledger rollups (migration 0002).

apply_rollups() folds a batch of newly appended transactions, held in a
staging table, into tx_daily_rollup and customer_activity. It runs inside the
same database transaction that appends the batch to the ledger, so the
rollups and the ledger commit (or roll back) together.

Rows are upserted in primary-key order. Two batches that touch the same
keys (adjacent shards sharing a boundary day, every shard touching most
customers) then lock those rows in the same order: the second waits for the
first to commit instead of deadlocking.
"""

from __future__ import annotations

import re

_IDENT = re.compile(r"[a-z_][a-z0-9_]*")  # used with fullmatch: "$" alone lets "tx\n" through

DAILY_UPSERT = """
INSERT INTO tx_daily_rollup AS r
    (day, channel, direction, cross_border, tx_count, volume_cents, first_ts, last_ts)
SELECT (t.ts AT TIME ZONE 'UTC')::date,
       t.channel,
       CASE WHEN s.is_internal AND d.is_internal THEN 'internal'
            WHEN s.is_internal THEN 'outbound' ELSE 'inbound' END,
       s.country <> d.country,
       count(*), sum(t.amount_cents), min(t.ts), max(t.ts)
FROM {src} t
JOIN accounts s ON s.account_id = t.src_account_id
JOIN accounts d ON d.account_id = t.dst_account_id
GROUP BY 1, 2, 3, 4
ORDER BY 1, 2, 3, 4
ON CONFLICT (day, channel, direction, cross_border) DO UPDATE SET
    tx_count     = r.tx_count + EXCLUDED.tx_count,
    volume_cents = r.volume_cents + EXCLUDED.volume_cents,
    first_ts     = LEAST(r.first_ts, EXCLUDED.first_ts),
    last_ts      = GREATEST(r.last_ts, EXCLUDED.last_ts)
"""

CUSTOMER_UPSERT = """
INSERT INTO customer_activity AS a (customer_id, tx_count, last_tx_ts)
SELECT customer_id, count(*), max(ts)
FROM (
    SELECT t.tx_id, t.ts, s.customer_id
    FROM {src} t JOIN accounts s ON s.account_id = t.src_account_id
    WHERE s.customer_id IS NOT NULL
    UNION
    SELECT t.tx_id, t.ts, d.customer_id
    FROM {src} t JOIN accounts d ON d.account_id = t.dst_account_id
    WHERE d.customer_id IS NOT NULL
) x
GROUP BY customer_id
ORDER BY customer_id
ON CONFLICT (customer_id) DO UPDATE SET
    tx_count   = a.tx_count + EXCLUDED.tx_count,
    last_tx_ts = GREATEST(a.last_tx_ts, EXCLUDED.last_tx_ts)
"""


def rollup_statements(source_table: str) -> list[str]:
    """The upserts that fold `source_table`'s transactions into the rollups.

    `source_table` is interpolated into SQL, so only plain lowercase
    identifiers are accepted (it is always a loader-chosen staging name).
    """
    if not _IDENT.fullmatch(source_table):
        raise ValueError(f"not a plain table name: {source_table!r}")
    return [DAILY_UPSERT.format(src=source_table), CUSTOMER_UPSERT.format(src=source_table)]


def apply_rollups(cur, source_table: str) -> None:
    for sql in rollup_statements(source_table):
        cur.execute(sql)  # nosec B608 (identifier validated above, no user input)
