from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Iterator, Sequence
from datetime import UTC, timedelta
from itertools import islice

from . import Finding, Transaction, Typology, threshold_score

CASH_DEPOSIT = "cash_deposit"
CASH_WITHDRAWAL = "cash_withdrawal"
STRUCTURE_MIN_CENTS = 300_000
STRUCTURE_MAX_CENTS = 999_999
STRUCTURE_COUNT = 3
STRUCTURE_WINDOW = timedelta(days=7)
LARGE_CASH_CENTS = 1_000_000
RAPID_MIN_CENTS = 1_000_000
RAPID_MIN_PERCENT = 80
RAPID_WINDOW = timedelta(hours=48)
FAN_COUNT = 10
FAN_WINDOW = timedelta(days=7)
CYCLE_LENGTHS = (3, 4)
CYCLE_WINDOW = timedelta(days=14)
CYCLE_EDGES_PER_ACCOUNT = 32
CYCLE_SEARCH_BUDGET = 128

RULE_NAMES = {
    "structuring_cash": ("Cash structuring below $10k", Typology.STRUCTURING),
    "rapid_pass_through": ("Rapid pass-through", Typology.RAPID),
    "fan_in": ("Fan-in transfers", Typology.FAN_IN),
    "fan_out": ("Fan-out transfers", Typology.FAN_OUT),
    "cycle": ("Internal transfer cycle", Typology.CYCLE),
    "large_cash": ("Large cash transaction", Typology.LARGE_CASH),
}


def finding(
    rule: str, customer: int, rows: Iterable[Transaction], ratio: float, narrative: str,
) -> Finding:
    name, typology = RULE_NAMES[rule]
    evidence = tuple(rows)
    return Finding(
        rule, name, typology, customer, threshold_score(ratio),
        sum(tx.amount_cents for tx in evidence), tuple(tx.tx_id for tx in evidence),
        evidence[-1].ts.astimezone(UTC), narrative,
    )


def dollars(cents: int) -> str:
    whole, remainder = divmod(cents, 100)
    return f"${whole:,}.{remainder:02d}"


def structuring_cash(customer: int, rows: Iterable[Transaction]) -> Iterator[Finding]:
    recent: deque[Transaction] = deque()
    for tx in rows:
        if (tx.channel != CASH_DEPOSIT or tx.dst_customer_id != customer
                or not STRUCTURE_MIN_CENTS <= tx.amount_cents <= STRUCTURE_MAX_CENTS):
            continue
        while recent and recent[0].ts < tx.ts - STRUCTURE_WINDOW:
            recent.popleft()
        recent.append(tx)
        if len(recent) >= STRUCTURE_COUNT:
            amounts = [item.amount_cents for item in recent]
            yield finding(
                "structuring_cash", customer, recent, len(recent) / STRUCTURE_COUNT,
                f"{len(recent)} cash deposits of {dollars(min(amounts))} to {dollars(max(amounts))}"
                f" within 7 days, totaling {dollars(sum(amounts))}.",
            )


def rapid_pass_through(
    account: int, customer: int, rows: Iterable[Transaction],
) -> Iterator[Finding]:
    recent: deque[tuple[Transaction, bool]] = deque()
    credits = debits = 0
    for tx in rows:
        if tx.src_account_id == tx.dst_account_id:
            continue
        inbound = tx.dst_account_id == account
        if not inbound and tx.src_account_id != account:
            continue
        cutoff = tx.ts - RAPID_WINDOW
        while recent and (recent[0][0].ts < cutoff or not recent[0][1]):
            old, was_credit = recent.popleft()
            if was_credit:
                credits -= old.amount_cents
            else:
                debits -= old.amount_cents
        if inbound:
            credits += tx.amount_cents
        elif recent:
            debits += tx.amount_cents
        else:
            continue
        recent.append((tx, inbound))
        if not inbound and credits >= RAPID_MIN_CENTS and debits * 100 >= credits * RAPID_MIN_PERCENT:
            yield finding(
                "rapid_pass_through", customer, (item for item, _ in recent), credits / RAPID_MIN_CENTS,
                f"{dollars(credits)} credited and {dollars(debits)} debited within 48 hours.",
            )


def fan_transfers(
    account: int, customer: int, rows: Iterable[Transaction], *, inbound: bool,
) -> Iterator[Finding]:
    recent: deque[tuple[Transaction, int]] = deque()
    counterparties: Counter[int] = Counter()
    rule = "fan_in" if inbound else "fan_out"
    direction = "senders" if inbound else "receivers"
    for tx in rows:
        endpoint = tx.dst_account_id if inbound else tx.src_account_id
        other = tx.src_account_id if inbound else tx.dst_account_id
        if endpoint != account or other == account or tx.channel in (CASH_DEPOSIT, CASH_WITHDRAWAL):
            continue
        while recent and recent[0][0].ts < tx.ts - FAN_WINDOW:
            _, old = recent.popleft()
            counterparties[old] -= 1
            if not counterparties[old]:
                del counterparties[old]
        recent.append((tx, other))
        counterparties[other] += 1
        if len(counterparties) >= FAN_COUNT and counterparties[other] == 1:
            yield finding(
                rule, customer, (item for item, _ in recent), len(counterparties) / FAN_COUNT,
                f"{len(counterparties)} distinct {direction} across {len(recent)} transfers within 7 days.",
            )


def fan_in(account: int, customer: int, rows: Iterable[Transaction]) -> Iterator[Finding]:
    yield from fan_transfers(account, customer, rows, inbound=True)


def fan_out(account: int, customer: int, rows: Iterable[Transaction]) -> Iterator[Finding]:
    yield from fan_transfers(account, customer, rows, inbound=False)


def cycle_path(closing: Transaction, incoming: dict[int, deque[Transaction]]) -> Sequence[Transaction]:
    cutoff = closing.ts - CYCLE_WINDOW
    start = closing.dst_account_id
    remaining = CYCLE_SEARCH_BUDGET

    def walk(path: tuple[Transaction, ...], seen: frozenset[int]) -> tuple[Transaction, ...]:
        nonlocal remaining
        head = path[0]
        candidates = incoming.get(head.src_account_id, ())
        for edge in islice(reversed(candidates), CYCLE_EDGES_PER_ACCOUNT):
            remaining -= 1
            if remaining < 0 or edge.ts < cutoff:
                break
            if (edge.ts, edge.tx_id) >= (head.ts, head.tx_id):
                continue
            origin = edge.src_account_id
            if origin == start:
                if len(path) + 1 in CYCLE_LENGTHS:
                    return (edge, *path)
            elif origin not in seen and len(path) + 1 < max(CYCLE_LENGTHS):
                found = walk((edge, *path), seen | {origin})
                if found:
                    return found
        return ()

    return walk((closing,), frozenset((start, closing.src_account_id)))


def cycle(rows: Iterable[Transaction]) -> Iterator[Finding]:
    incoming: dict[int, deque[Transaction]] = defaultdict(deque)
    recent: deque[Transaction] = deque()
    for tx in rows:
        if (tx.src_customer_id is None or tx.dst_customer_id is None or tx.src_account_id == tx.dst_account_id
                or tx.channel in (CASH_DEPOSIT, CASH_WITHDRAWAL)):
            continue
        cutoff = tx.ts - CYCLE_WINDOW
        while recent and recent[0].ts < cutoff:
            old = recent.popleft()
            edges = incoming[old.dst_account_id]
            edges.popleft()
            if not edges:
                del incoming[old.dst_account_id]
        path = cycle_path(tx, incoming)
        if path:
            days = (tx.ts - path[0].ts) / timedelta(days=1)
            yield finding(
                "cycle", tx.dst_customer_id, path, 1 + (1 - days / CYCLE_WINDOW.days),
                f"Funds moved around {len(path)} internal accounts and returned in {days:.1f} days.",
            )
        incoming[tx.dst_account_id].append(tx)
        recent.append(tx)


def large_cash(rows: Iterable[Transaction]) -> Iterator[Finding]:
    for tx in rows:
        if tx.channel == CASH_DEPOSIT:
            customer = tx.dst_customer_id
        elif tx.channel == CASH_WITHDRAWAL:
            customer = tx.src_customer_id
        else:
            continue
        if customer is not None and tx.amount_cents >= LARGE_CASH_CENTS:
            yield finding(
                "large_cash", customer, (tx,), tx.amount_cents / LARGE_CASH_CENTS,
                f"Single {tx.channel.replace('_', ' ')} of {dollars(tx.amount_cents)}.",
            )
