from datetime import UTC, datetime, timedelta

import pytest

from vigilia.domain.alerts import Finding, Severity, Transaction, Typology, severity_for, threshold_score
from vigilia.domain.alerts.rules import (
    cycle,
    fan_in,
    fan_out,
    large_cash,
    rapid_pass_through,
    structuring_cash,
)

START = datetime(2026, 3, 1, tzinfo=UTC)


def tx(num, src=99, dst=1, cents=350_000, channel="ach", hour=0):
    return Transaction(num, START + timedelta(hours=hour), src, dst, cents, channel,
                       src if src < 50 else None, dst if dst < 50 else None)


@pytest.mark.parametrize("score, severity, days", [
    (0, Severity.LOW, 14), (49, Severity.LOW, 14), (50, Severity.MEDIUM, 7),
    (69, Severity.MEDIUM, 7), (70, Severity.HIGH, 3), (84, Severity.HIGH, 3),
    (85, Severity.CRITICAL, 1), (100, Severity.CRITICAL, 1),
])
def test_severity_and_sla(score, severity, days):
    evidence = Finding("large_cash", "Large cash", Typology.LARGE_CASH, 1, score, 100, (1,), START, "")
    assert severity_for(score) == evidence.severity == severity
    assert evidence.due_at == START + timedelta(days=days)


@pytest.mark.parametrize("ratio, score", [(-2, 0), (1, 50), (2, 75), (3, 100), (20, 100)])
def test_score(ratio, score):
    assert threshold_score(ratio) == score


def test_structuring_inclusive_window_and_threshold():
    rows = [
        tx(1, cents=300_000, channel="cash_deposit"),
        tx(2, cents=999_999, channel="cash_deposit", hour=40),
        tx(3, cents=400_000, channel="cash_deposit", hour=168),
    ]
    [hit] = list(structuring_cash(1, rows))
    assert hit.transaction_ids == (1, 2, 3)
    assert hit.amount_cents == 1_699_999
    assert hit.detected_at == rows[-1].ts
    assert hit.customer_id == 1
    assert "$3,000.00 to $9,999.99" in hit.narrative


@pytest.mark.parametrize("changes", [
    {"hour": 169}, {"dst": 2}, {"channel": "cash_withdrawal"}, {"cents": 299_999}, {"cents": 1_000_000},
])
def test_structuring_rejects_nonmatching_third_deposit(changes):
    third = {"channel": "cash_deposit", **changes}
    rows = [tx(1, channel="cash_deposit"), tx(2, channel="cash_deposit"), tx(3, **third)]
    assert list(structuring_cash(1, rows)) == []


def test_rapid_uses_multiple_credits_and_debits_at_cutoffs():
    rows = [tx(1, 1, 99, 900_000), tx(2, cents=500_000, hour=1), tx(3, cents=500_000, hour=2),
            tx(4, 1, 99, 400_000, hour=24), tx(5, 1, 99, 400_000, hour=49)]
    [hit] = list(rapid_pass_through(1, 1, rows))
    assert hit.transaction_ids == (2, 3, 4, 5)
    assert hit.amount_cents == 1_800_000
    assert hit.score == 50


@pytest.mark.parametrize("rows", [
    [tx(1, cents=999_999), tx(2, 1, 99, 800_000, hour=48)],
    [tx(1, cents=1_000_000), tx(2, 1, 99, 799_999, hour=48)],
    [tx(1, cents=1_000_000), tx(2, 1, 99, 800_000, hour=49)],
    [tx(1, 1, 99, 900_000), tx(2, cents=1_000_000, hour=1)],
    [tx(1, 1, 1, 1_000_000), tx(2, 1, 99, 800_000, hour=48)],
    [tx(1, cents=1_000_000), tx(2, 1, 1, 800_000)],
    [tx(1, cents=1_000_000), tx(2, 2, 99, 800_000)],
    [tx(1, cents=100_000), tx(2, 1, 99, 1_000_000, hour=1), tx(3, cents=1_000_000, hour=49),
     tx(4, 1, 99, 100_000, hour=50)],
])
def test_rapid_rejects_unrelated_debits(rows):
    assert list(rapid_pass_through(1, 1, rows)) == []


@pytest.mark.parametrize("rule, inbound", [(fan_in, True), (fan_out, False)])
def test_fan_distinct_counterparties_and_window(rule, inbound):
    def edge(num, other, hour=0, channel="ach"):
        src, dst = (other, 1) if inbound else (1, other)
        return tx(num, src, dst, hour=hour, channel=channel)

    first = [edge(i, i + 100) for i in range(1, 10)]
    [hit] = list(rule(1, 1, [*first, edge(10, 101), edge(11, 111, hour=168)]))
    assert hit.transaction_ids == tuple(range(1, 12))
    assert hit.typology == (Typology.FAN_IN if inbound else Typology.FAN_OUT)
    for final in (edge(10, 101), edge(10, 110, hour=169), edge(10, 110, channel="cash_deposit"),
                  edge(10, 1), tx(10, 88, 89)):
        assert list(rule(1, 1, [*first, final])) == []


@pytest.mark.parametrize("length", [3, 4])
def test_cycle_returns_to_origin_in_time(length):
    rows = [tx(num, num, num + 1, hour=num) for num in range(1, length)]
    rows.append(tx(length, length, 1, hour=337))
    [hit] = list(cycle(rows))
    assert hit.customer_id == 1
    assert hit.transaction_ids == tuple(range(1, length + 1))
    assert hit.score == 50


@pytest.mark.parametrize("rows", [
    [tx(1, 1, 2), tx(2, 2, 1)],
    [tx(1, 1, 2), tx(2, 2, 3), tx(3, 3, 1, hour=337)],
    [tx(1, 1, 2), tx(2, 3, 1), tx(3, 2, 3)],
    [tx(1, 1, 2), tx(2, 2, 99), tx(3, 99, 1)],
    [tx(1, 1, 2), tx(2, 2, 3), tx(3, 3, 4), tx(4, 4, 5), tx(5, 5, 1)],
    [tx(1, 1, 2), tx(2, 2, 2), tx(3, 2, 1)],
    [tx(1, 1, 2, channel="cash_deposit"), tx(2, 2, 3), tx(3, 3, 1)],
])
def test_cycle_rejects_invalid_paths(rows):
    assert list(cycle(rows)) == []


def test_large_cash_requires_cash_channel_internal_customer_and_threshold():
    rows = [tx(1, cents=1_000_000, channel="cash_deposit"),
            tx(2, 2, 99, 3_000_000, "cash_withdrawal"), tx(3, cents=2_000_000),
            tx(4, cents=999_999, channel="cash_deposit"),
            tx(5, 99, 100, 1_000_000, "cash_deposit"), tx(6, 99, 2, 1_000_000, "cash_withdrawal")]
    assert [(hit.customer_id, hit.score, hit.transaction_ids) for hit in large_cash(rows)] == [
        (1, 50, (1,)), (2, 100, (2,)),
    ]
