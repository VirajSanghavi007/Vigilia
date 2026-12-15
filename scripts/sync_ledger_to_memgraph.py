import argparse
import os
from contextlib import closing

from vigilia.domain.graph.ledger import DEFAULT_HOT_DAYS, LedgerGraphSync
from vigilia.infra.db.config import database_url
from vigilia.infra.graph.ledger_sync import MemgraphLedger


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=DEFAULT_HOT_DAYS)
    parser.add_argument("--uri", default=os.environ.get("MEMGRAPH_URI", "bolt://127.0.0.1:7687"))
    args = parser.parse_args()
    if not 1 <= args.days < 3_652_059:
        parser.error("--days must be between 1 and 3652058")
    with closing(MemgraphLedger(database_url(), args.uri)) as store:
        job: LedgerGraphSync = store
        result = job.run(args.days, lambda text: print(text, flush=True))
    print(
        f"Synced {result.transferred} transfers, evicted {result.evicted}, "
        f"watermark {result.last_id}, UTC window [{result.hot_start}, {result.hot_end})."
    )


if __name__ == "__main__":
    main()
