from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import TYPE_CHECKING

import numpy as np

from vigilia.domain.alerts import Finding, Transaction, rules

if TYPE_CHECKING:
    import pandas as pd


def alert_metrics(
    truth: np.ndarray, scores: np.ndarray, budget: int, *, abstain: bool = False,
) -> dict[str, float | None]:
    from sklearn.metrics import average_precision_score, roc_auc_score

    if not len(truth) or truth.shape != scores.shape or budget < 1 or not np.isfinite(scores).all():
        raise ValueError("Expected aligned nonempty truth and finite scores with a positive alert budget")
    positives = int(truth.sum())
    rank = np.argsort(-scores, kind="stable")
    if abstain:
        rank = rank[scores[rank] > 0]
    selected = rank[:budget]
    return {
        "pr_auc": float(average_precision_score(truth, scores)) if positives else None,
        "roc_auc": float(roc_auc_score(truth, scores)) if 0 < positives < len(truth) else None,
        "recall_at_budget": float(truth[selected].sum() / positives) if positives else None,
        "alerts": float(len(selected)),
    }


def replay_rules(rows: pd.DataFrame, owners: dict[int, int]) -> np.ndarray:
    transactions = []
    by_account: dict[int, list[Transaction]] = defaultdict(list)
    by_recipient: dict[int, list[Transaction]] = defaultdict(list)
    for tx_id, ts, src, dst, cents, channel in rows.itertuples(index=False, name=None):
        source, target = owners.get(src), owners.get(dst)
        tx = Transaction(tx_id, ts, src, dst, cents, channel, source, target)
        transactions.append(tx)
        if source is not None:
            by_account[src].append(tx)
        if target is not None:
            by_recipient[target].append(tx)
            if dst != src:
                by_account[dst].append(tx)

    findings: list[Iterable[Finding]] = [rules.cycle(transactions), rules.large_cash(transactions)]
    findings.extend(rules.structuring_cash(customer, items) for customer, items in by_recipient.items())
    for account, items in by_account.items():
        customer = owners[account]
        findings.extend([
            rules.rapid_pass_through(account, customer, items),
            rules.fan_in(account, customer, items),
            rules.fan_out(account, customer, items),
        ])
    scores: dict[int, int] = defaultdict(int)
    for stream in findings:
        for finding in stream:
            trigger = finding.transaction_ids[-1]
            scores[trigger] = max(scores[trigger], finding.score)
    return np.fromiter((scores.get(tx.tx_id, 0) for tx in transactions), dtype=np.float64, count=len(transactions))
