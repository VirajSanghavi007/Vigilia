from collections.abc import Iterator
from heapq import heappush, heapreplace
from itertools import count
from time import monotonic

from vigilia.domain.alerts import Finding
from vigilia.domain.alerts.rules import RULE_NAMES
from vigilia.infra.db.alerts_repo import run_detection
from vigilia.infra.db.config import database_url
from vigilia.infra.db.migrate import upgrade_to_head

MAX_PER_RULE = 500
STAGES = 5


def select_findings(findings: Iterator[Finding]) -> list[Finding]:
    buckets = {rule: [] for rule in RULE_NAMES}
    sequence = count()
    for item in findings:
        heap = buckets[item.rule]
        candidate = (item.rank, next(sequence), item)
        if len(heap) < MAX_PER_RULE:
            heappush(heap, candidate)
        elif candidate[:2] > heap[0][:2]:
            heapreplace(heap, candidate)
    return [item for heap in buckets.values() for _, _, item in sorted(heap, reverse=True)]


def main() -> None:
    url = database_url()
    print("Checking alert schema", flush=True)
    upgrade_to_head(url)
    start = monotonic()
    stage = 0

    def progress(label: str) -> None:
        nonlocal stage
        elapsed = monotonic() - start
        eta = f"{elapsed / stage * (STAGES - stage):.0f}s" if stage else "pending"
        print(f"{stage}/{STAGES} ({stage / STAGES:.0%}) - elapsed {elapsed:.0f}s, eta {eta} - {label}",
              flush=True)
        stage += 1

    counts = run_detection(url, select_findings, progress)
    progress("Done")
    for rule in RULE_NAMES:
        print(f"{rule}: {counts[rule]}")
    print(f"Total selected: {sum(counts.values())}")


if __name__ == "__main__":
    main()
