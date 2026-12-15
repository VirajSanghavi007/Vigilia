"""Unit tests for the synthetic bank-data generator's pure parts: amounts,
payment splitting, presets, leakage-gate folds and typology fidelity checks.
No world is built and nothing is written to disk."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from vigilia.ml.synthetic import amounts, config, typologies, validate
from vigilia.ml.synthetic.timeline import CH, build_calendar
from vigilia.ml.synthetic.typologies import (
    MAX_PIECES,
    PIECE,
    SPLIT_TRIGGER,
    SPLIT_WINDOW_S,
    PatternFactory,
    _Pattern,
)
from vigilia.ml.synthetic.world import SLOT_CHECKING, SLOT_OPERATING


@pytest.fixture
def rng() -> np.random.Generator:
    return np.random.default_rng(123)


@pytest.fixture
def factory() -> PatternFactory:
    # pieces() / send() / amount() use no world state, so skip building one.
    f = object.__new__(PatternFactory)
    f.person_accts = set()
    f.sched = _AnyTime()
    return f


class _AnyTime:
    """Stub schedule that accepts every time, so piece tests stay about splitting."""

    def fits(self, ts, ch):
        return True

    def after(self, rng, ts0, min_h, max_h, ch):
        return ts0 + 1


# ---- amounts ----------------------------------------------------------------------------

def test_cash_rounding_never_keeps_cents(rng):
    out = amounts.apply_rounding(rng, np.arange(101, 50_000, 37), "cash")
    assert (out % 100 == 0).all() and (out > 0).all()


def test_cents_style_leaves_amounts_alone(rng):
    x = np.arange(1, 10_000, 7)
    assert (amounts.apply_rounding(rng, x, "cents") == x).all()


def test_rounding_hits_every_unit(rng):
    out = amounts.apply_rounding(rng, np.full(20_000, 123_456_78), "transfer")
    for unit in (100_000, 10_000, 5_000, 1_000, 100):
        assert (out % unit == 0).any()


def test_atm_is_multiples_of_20_under_cap(rng):
    out = amounts.atm_cents(rng, 300, 5_000, cap=800)
    assert (out % 2000 == 0).all() and out.min() >= 2000 and out.max() <= 80_000


@pytest.mark.parametrize("parts", [1, 2, 7])
def test_split_amount_conserves_total(rng, parts):
    pieces = amounts.split_amount(rng, 1_000_000, parts)
    assert len(pieces) == parts and pieces.sum() == 1_000_000 and (pieces > 0).all()


def test_lognormal_is_positive_with_the_right_median(rng):
    out = amounts.lognormal_cents(rng, 50.0, 0.5, 20_000)
    assert out.min() >= 1 and 4_700 < np.median(out) < 5_300


# ---- payment splitting --------------------------------------------------------------------

def test_small_payment_is_not_split(factory, rng):
    median = PIECE[CH["ach"]][0]
    cents = int(SPLIT_TRIGGER * median * 100) - 1
    assert factory.pieces(rng, cents, CH["ach"]) == [cents]


def test_channels_without_a_piece_size_are_not_split(factory, rng):
    assert factory.pieces(rng, 900_000, CH["cash_deposit"]) == [900_000]


@pytest.mark.parametrize("ch", sorted(PIECE))
def test_large_payment_split_conserves_money(factory, rng, ch):
    for cents in (int(SPLIT_TRIGGER * PIECE[ch][0] * 100) + 1, 5_000_000, 90_000_000):
        parts = factory.pieces(rng, cents, ch)
        assert sum(parts) == cents
        assert all(p > 0 for p in parts)
        assert len(parts) <= MAX_PIECES
        if cents > 10 * PIECE[ch][0] * 100:
            assert len(parts) > 1


def test_split_pieces_look_like_the_rail(factory, rng):
    """Below the piece cap, pieces sit near the rail's piece median, not one lump."""
    parts = np.concatenate([factory.pieces(rng, 200_000, CH["p2p"]) for _ in range(300)])
    median = PIECE[CH["p2p"]][0] * 100
    assert 0.5 * median < np.median(parts) < 2.5 * median


def test_send_spreads_pieces_inside_the_window(factory, rng):
    p = _Pattern("pass_through", [1])
    factory.send(p, rng, 1_000_000, 11, 22, 4_000_000, CH["ach"], "out")
    ts = [r[0] for r in p.rows]
    assert len(p.rows) > 1 and min(ts) == 1_000_000 and max(ts) < 1_000_000 + SPLIT_WINDOW_S
    assert sum(r[3] for r in p.rows) == 4_000_000
    assert {(r[1], r[2], r[4], r[5]) for r in p.rows} == {(11, 22, CH["ach"], "out")}


def test_send_skips_unscheduled_payments(factory, rng):
    p = _Pattern("layering", [1])
    factory.send(p, rng, None, 1, 2, 5_000_000, CH["ach"], "hop")
    assert p.rows == []


def test_p2p_over_the_limit_moves_to_ach():
    assert PatternFactory.p2p_ok(CH["p2p"], typologies.P2P_MAX_CENTS + 1) == CH["ach"]
    assert PatternFactory.p2p_ok(CH["p2p"], typologies.P2P_MAX_CENTS) == CH["p2p"]
    assert PatternFactory.p2p_ok(CH["wire_domestic"], 10**9) == CH["wire_domestic"]


# ---- config -------------------------------------------------------------------------------

def test_unknown_preset_is_refused():
    with pytest.raises(ValueError, match="unknown preset"):
        config.get_preset("huge")


def test_fingerprint_tracks_every_setting():
    a = config.get_preset("dev")
    assert a.fingerprint() == config.get_preset("dev").fingerprint()
    assert a.fingerprint() != config.get_preset("dev", illicit_rate=0.002).fingerprint()
    assert config.get_preset("dev", n_customers=1001, shard_size=250).n_shards == 5


# ---- leakage gate folds -------------------------------------------------------------------

def test_folds_keep_each_pattern_in_one_fold(rng):
    y = np.r_[np.zeros(300, np.int8), np.ones(60, np.int8)]
    group = np.r_[np.zeros(300, np.int64), np.repeat(np.arange(1, 13), 5)]
    fold = validate._folds(y, group, rng)
    for g in range(1, 13):
        assert len(set(fold[group == g])) == 1
    assert set(fold[y == 1]) == set(range(validate.N_FOLDS))


# ---- typology fidelity checks -----------------------------------------------------------------

def _frame(rows):
    df = pd.DataFrame(rows, columns=["ts", "src_account_id", "dst_account_id", "amount_cents", "channel", "role"])
    df["ts"] = pd.to_datetime(df["ts"], unit="h", utc=True)
    return df


def test_structuring_checks():
    good = _frame([(0, 9, 1, 900_000, "cash_deposit", "placement"), (24, 9, 1, 800_000, "cash_deposit", "placement"),
                   (48, 9, 1, 700_000, "cash_deposit", "placement"), (60, 1, 5, 2_000_000, "ach", "exit")])
    assert all(validate._check_pattern("structuring", good).values())
    over = good.copy()
    over.loc[0, "amount_cents"] = validate.CTR_THRESHOLD_CENTS
    assert not validate._check_pattern("structuring", over)["placements_below_ctr"]


def test_pass_through_must_leave_fast():
    fast = _frame([(0, 9, 1, 100_000, "ach", "in"), (10, 1, 5, 95_000, "ach", "out")])
    slow = _frame([(0, 9, 1, 100_000, "ach", "in"), (validate.PASS_THROUGH_MAX_HOURS + 1, 1, 5, 95_000, "ach", "out")])
    assert validate._check_pattern("pass_through", fast)["fast_exit"]
    assert not validate._check_pattern("pass_through", slow)["fast_exit"]


def test_layering_split_hops_compare_per_edge():
    """Split hop pieces are summed per edge; an edge that forwards more than
    entered the chain fails."""
    rows = [(0, 9, 1, 1_000_000, "wire_domestic", "in"),
            (2, 1, 2, 500_000, "ach", "hop"), (2, 1, 2, 490_000, "ach", "hop"),
            (5, 2, 3, 970_000, "ach", "hop"), (9, 3, 7, 950_000, "ach", "exit")]
    res = validate._check_pattern("layering", _frame(rows))
    assert res["hops_not_growing"] and res["cycle_matches_type"] and res["has_hops"]
    grown = rows[:-2] + [(5, 2, 3, 1_100_000, "ach", "hop"), (9, 3, 7, 950_000, "ach", "exit")]
    assert not validate._check_pattern("layering", _frame(grown))["hops_not_growing"]


def test_cycle_must_return_to_the_first_account():
    rows = [(0, 9, 1, 1_000_000, "ach", "in"), (2, 1, 2, 990_000, "ach", "hop"), (4, 2, 1, 980_000, "ach", "hop"),
            (8, 1, 7, 970_000, "ach", "exit")]
    assert validate._check_pattern("layering_cycle", _frame(rows))["cycle_matches_type"]
    assert not validate._check_pattern("layering", _frame(rows))["cycle_matches_type"]


def test_fan_in_needs_many_senders():
    few = _frame([(0, s, 1, 10_000, "p2p", "in") for s in range(4)] + [(9, 1, 5, 30_000, "p2p", "out")])
    many = _frame([(0, s, 1, 10_000, "p2p", "in") for s in range(6)] + [(9, 1, 5, 50_000, "p2p", "out")])
    assert not validate._check_pattern("fan_in_out", few)["many_senders"]
    assert validate._check_pattern("fan_in_out", many)["many_senders"]


# ---- licit look-alikes ------------------------------------------------------------------------

@pytest.fixture(scope="module")
def tiny_ctx():
    from vigilia.ml.synthetic.behaviour import ShardContext
    from vigilia.ml.synthetic.world import build_world
    return ShardContext.build(build_world(config.get_preset("tiny"), 5))


def _rows(buf):
    return pd.DataFrame(buf.columns()) if len(buf) else pd.DataFrame(columns=["days", "src", "dst", "cents", "channel"])


def test_p2p_or_ach_respects_the_rail_limit():
    from vigilia.ml.synthetic import behaviour
    lim = behaviour.P2P_LIMIT_CENTS
    assert behaviour.P2P_LIMIT_CENTS == typologies.P2P_MAX_CENTS
    assert list(behaviour._p2p_or_ach(np.array([lim, lim + 1]))) == [CH["p2p"], CH["ach"]]


def test_pay_on_pays_roughly_the_total_soon_after(tiny_ctx, rng):
    from vigilia.ml.synthetic.behaviour import TxBuffer, pay_on
    world = tiny_ctx.world
    i = int(tiny_ctx.ind_idx[0])
    src = int(world.account_id(i, SLOT_CHECKING))
    buf = TxBuffer()
    days = np.array([10, 40, 70])
    totals = np.array([300_000, 1_200_000, 5_000_000])
    n = pay_on(tiny_ctx, rng, buf, i, src, days, totals, world.cal.n_days, (0.4, 0.3, 0.3, 0.0, 0.0, 0.0))
    df = _rows(buf)
    assert n == len(df) > 0 and (df["src"] == src).all()
    assert df["days"].min() >= 10 and df["days"].max() <= 70 + 3 + 3  # 0-3 days, plus weekend roll
    # rounding moves each payment a little, never the total by more than a few percent
    assert 0.9 * totals.sum() < df["cents"].sum() < 1.1 * totals.sum()


def test_pay_on_to_fellow_customers_never_pays_itself(tiny_ctx, rng):
    from vigilia.ml.synthetic.behaviour import P2P_LIMIT_CENTS, TxBuffer, pay_on
    world = tiny_ctx.world
    i = int(tiny_ctx.ind_idx[0])
    src = int(world.account_id(i, SLOT_CHECKING))
    buf = TxBuffer()
    pay_on(tiny_ctx, rng, buf, i, src, np.arange(5, 150, 3), np.full(49, 2_000_000), world.cal.n_days,
           (0.0, 0.0, 0.0, 1.0, 0.0, 0.0))
    df = _rows(buf)
    internal = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    assert len(df) and df["dst"].isin(internal).all() and (df["dst"] != src).all()
    assert set(df["channel"]) <= {CH["ach"], CH["p2p"], CH["wire_domestic"]}
    assert (df.loc[df["channel"] == CH["p2p"], "cents"] <= P2P_LIMIT_CENTS).all()


def test_pay_on_abroad_goes_by_international_wire(tiny_ctx, rng):
    from vigilia.ml.synthetic.behaviour import TxBuffer, pay_on
    buf = TxBuffer()
    pay_on(tiny_ctx, rng, buf, 0, 1, np.array([20, 30]), np.array([900_000, 900_000]),
           tiny_ctx.world.cal.n_days, (0, 0, 0, 0, 0, 1.0))
    assert set(_rows(buf)["channel"]) == {CH["wire_international"]}


def test_pay_on_stops_at_account_close(tiny_ctx, rng):
    from vigilia.ml.synthetic.behaviour import TxBuffer, pay_on
    buf = TxBuffer()
    pay_on(tiny_ctx, rng, buf, 0, 1, np.full(50, 100), np.full(50, 500_000), 101, (0, 1.0, 0, 0, 0, 0))
    assert _rows(buf)["days"].max() <= 100


def test_individual_lookalikes_produce_every_honest_shape(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _individual_lookalikes
    world = tiny_ctx.world
    buf = TxBuffer()
    for i in tiny_ctx.ind_idx:
        lo, hi = world.active_range(int(i))
        if hi > lo:
            act = np.zeros(world.cal.n_days)
            act[lo:hi] = 1.0
            _individual_lookalikes(tiny_ctx, int(i), buf, 11, hi, act, int(world.account_id(int(i), SLOT_CHECKING)))
    df = _rows(buf)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    cash_in = df[df["channel"] == CH["cash_deposit"]]
    assert (cash_in["cents"] > 300_000).any()  # (d) large cash deposits
    assert (df["channel"] == CH["wire_domestic"]).any()  # (c) inbound wires
    assert (df["src"].isin(checking) & df["dst"].isin(checking)).any()  # (a)/(b) customer to customer
    inbound = df[df["dst"].isin(checking)].groupby("dst")["src"].nunique()
    assert inbound.max() >= 3  # (a) many payers into one account


def test_corporate_lookalikes_pay_most_money_on(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _corporate_lookalikes
    world = tiny_ctx.world
    rev = np.full(world.cal.n_days, 80_000.0)
    seen_in = seen_out = 0
    for i in tiny_ctx.corp_idx:
        lo, hi = world.active_range(int(i))
        act = np.zeros(world.cal.n_days)
        act[lo:hi] = 1.0
        op = int(world.account_id(int(i), SLOT_OPERATING))
        buf = TxBuffer()
        _corporate_lookalikes(tiny_ctx, int(i), buf, 11, hi, act, op, rev, True)
        df = _rows(buf)
        seen_in += int((df["dst"] == op).sum())
        seen_out += int((df["src"] == op).sum())
    assert seen_in > 0 and seen_out > 0


# ---- person-to-person rails and actor reuse (typologies) -------------------------------

def test_ach_between_people_mostly_moves_to_p2p(factory):
    factory.person_accts = {11, 22}
    r = np.random.default_rng(3)
    chans = []
    for _ in range(400):
        p = _Pattern("layering", [1])
        factory.send(p, r, 1_000, 11, 22, 50_000, CH["ach"], "hop")
        chans.append(p.rows[0][4])
    share_ach = np.mean(np.array(chans) == CH["ach"])
    assert 0.15 < share_ach < 0.35  # PERSON_ACH_KEEP = 0.25


def test_ach_to_a_company_stays_ach(factory, rng):
    factory.person_accts = {11}
    p = _Pattern("pass_through", [1])
    for _ in range(50):
        factory.send(p, rng, 1_000, 11, 99, 50_000, CH["ach"], "in")
    assert {r[4] for r in p.rows} == {CH["ach"]}


def test_p2p_pieces_never_exceed_the_limit(factory, rng):
    factory.person_accts = {11, 22}
    p = _Pattern("pass_through", [1])
    for _ in range(30):
        factory.send(p, rng, 1_000, 11, 22, 600_000, CH["ach"], "out")  # $6k: P2P-sized pieces
        factory.send(p, rng, 1_000, 11, 22, 9_000_000, CH["ach"], "out")  # $90k: pieces too big for P2P
    p2p = [r[3] for r in p.rows if r[4] == CH["p2p"]]
    assert p2p and max(p2p) <= typologies.P2P_MAX_CENTS
    assert all(r[4] == CH["ach"] for r in p.rows if r[3] > typologies.P2P_MAX_CENTS)


def test_pick_alive_prefers_unused_actors(tiny_ctx):
    world = tiny_ctx.world
    f = PatternFactory(world, 5)
    pool = np.asarray(f.mules)
    r = np.random.default_rng(0)
    hits = 0
    for _ in range(40):
        f.uses[:] = 0
        f.uses[pool[1:]] = 5  # everyone but the first already used five times
        hits += int(f.pick_alive(r, pool, 30)[0][0] == pool[0])
    # weight 1 vs 1/36 each: the fresh actor wins far more than its 1/len(pool) share
    assert hits / 40 > 3 / len(pool)


def test_pick_alive_counts_each_use(tiny_ctx):
    f = PatternFactory(tiny_ctx.world, 5)
    (who,), _ = f.pick_alive(np.random.default_rng(1), np.asarray(f.mules), 30)
    assert f.uses[who] == 1 and f.uses.sum() == 1


def test_injection_spreads_illicit_transactions_and_pattern_starts_over_every_month(monkeypatch):
    from vigilia.ml.synthetic.world import build_world

    world = build_world(config.get_preset("gnn-dev"), seed=7)
    finish = Mock(side_effect=lambda world, factory, rows, patterns: (rows, patterns))
    monkeypatch.setattr(typologies, "_finish", finish)
    rows, patterns = typologies.inject_patterns(world, seed=7, n_normal=425_067)

    months = np.arange("2024-01", "2025-01", dtype="datetime64[M]")
    for timestamps in ([row[0] for row in rows], [pattern["start_ts"] for pattern in patterns]):
        actual = np.array(timestamps, dtype="datetime64[s]").astype("datetime64[M]")
        counts = np.array([(actual == month).sum() for month in months])
        assert counts.min() >= counts.mean() / 3
    assert len(rows) == 2_176


def test_spreading_preserves_pattern_rows_and_respects_actor_and_channel_windows():
    cal = build_calendar(date(2024, 1, 1), 3)
    world = SimpleNamespace(cal=cal, onboard_day=np.array([29]), close_day=np.array([43]))
    channel = CH["ach"]
    first = int(cal.to_ts(29, 6 * 3600))
    last = int(cal.to_ts(30, 7 * 3600))
    rows = [(first, 1, 2, 10_000, channel, "in"), (last, 2, 3, 9_000, channel, "out")]
    patterns = [_Pattern("pass_through", [0], list(rows)) for _ in range(2)]

    typologies._spread_patterns(world, patterns, seed=0)

    assert {p.rows[0][0] for p in patterns} == {first, first + 7 * 86400}
    for pattern in patterns:
        shift = pattern.rows[0][0] - first
        assert pattern.rows == [(ts + shift, *rest) for ts, *rest in rows]


# ---- everyday counterparty flows (behaviour) ------------------------------------------------

def _act(world, i):
    lo, hi = world.active_range(int(i))
    act = np.zeros(world.cal.n_days)
    act[lo:hi] = 1.0
    return act


def test_individual_everyday_adds_ach_between_people_and_to_firms(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import P2P_LIMIT_CENTS, TxBuffer, _individual_everyday
    world = tiny_ctx.world
    buf = TxBuffer()
    for i in tiny_ctx.ind_idx:
        _individual_everyday(tiny_ctx, int(i), buf, 11, _act(world, i), int(world.account_id(int(i), SLOT_CHECKING)))
    df = _rows(buf)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    operating = set(world.account_id(tiny_ctx.corp_idx, SLOT_OPERATING).tolist())
    ach = df[df["channel"] == CH["ach"]]
    assert (ach["src"].isin(checking) & ~ach["dst"].isin(checking | operating)).any()  # (f) to an outside person
    assert (ach["dst"].isin(checking) & ~ach["src"].isin(checking | operating)).any()  # (e) from a tenant
    assert (ach["src"].isin(checking) & ach["dst"].isin(operating)).any()  # (h) paying a firm here
    assert (df["src"].isin(checking) & df["dst"].isin(checking)).any()  # (g) family at this bank
    assert (df["src"] != df["dst"]).all()
    assert (df.loc[df["channel"] == CH["p2p"], "cents"] <= P2P_LIMIT_CENTS).all()



def test_individual_everyday_adds_large_cash_and_personal_wires(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _individual_everyday
    world = tiny_ctx.world
    buf = TxBuffer()
    for i in tiny_ctx.ind_idx:
        _individual_everyday(tiny_ctx, int(i), buf, 11, _act(world, i), int(world.account_id(int(i), SLOT_CHECKING)))
    df = _rows(buf)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    cash = df[df["channel"] == CH["cash_deposit"]]
    assert len(cash) and cash["dst"].isin(checking).all()  # (l)
    assert cash["cents"].between(200_000, 1_400_000).all()
    assert ((cash["cents"] >= 800_000) & (cash["cents"] < 1_000_000)).any()  # some just under the CTR line
    wires = df[df["channel"] == CH["wire_domestic"]]
    assert (wires["dst"].isin(checking) & ~wires["src"].isin(checking)).any()  # (m) in
    assert (wires["src"].isin(checking) & ~wires["dst"].isin(checking)).any()  # (m) out
    assert wires["cents"].median() > 300_000  # wires are the large payments

def test_individual_everyday_stays_inside_the_account_life(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _individual_everyday
    world = tiny_ctx.world
    for i in tiny_ctx.ind_idx[:200]:
        lo, hi = world.active_range(int(i))
        chk = int(world.account_id(int(i), SLOT_CHECKING))
        buf = TxBuffer()
        _individual_everyday(tiny_ctx, int(i), buf, 11, _act(world, i), chk)
        df = _rows(buf)
        mine = df[(df["src"] == chk) | (df["dst"] == chk)]
        assert len(mine) == len(df)
        if len(df):
            assert df["days"].min() >= lo and df["days"].max() < hi


def test_corporate_everyday_adds_owner_draws_cards_and_people_paying(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _corporate_everyday
    world = tiny_ctx.world
    rev = np.full(world.cal.n_days, 60_000.0)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    draws = card = people_in = 0
    for i in tiny_ctx.corp_idx:
        op = int(world.account_id(int(i), SLOT_OPERATING))
        buf = TxBuffer()
        _corporate_everyday(tiny_ctx, int(i), buf, 11, _act(world, i), op, rev)
        df = _rows(buf)
        draws += int(((df["src"] == op) & df["dst"].isin(checking)).sum())
        card += int(((df["src"] == op) & (df["channel"] == CH["card"])).sum())
        people_in += int(((df["dst"] == op) & (df["channel"] == CH["ach"])).sum())
    assert draws > 0 and card > 0 and people_in > 0


def test_owner_draw_is_a_small_share_of_revenue(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _corporate_everyday
    world = tiny_ctx.world
    rev = np.full(world.cal.n_days, 60_000.0)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    amounts_ = []
    for i in tiny_ctx.corp_idx:
        op = int(world.account_id(int(i), SLOT_OPERATING))
        buf = TxBuffer()
        _corporate_everyday(tiny_ctx, int(i), buf, 11, _act(world, i), op, rev)
        df = _rows(buf)
        amounts_ += df.loc[(df["src"] == op) & df["dst"].isin(checking), "cents"].tolist()
    med = np.median(amounts_) / 100
    assert 1_200 < med < 4_800  # ~4% of $60k monthly revenue


# ---- re-timing pieces onto their own rail (generator 1.1) -------------------------------

@pytest.fixture
def sched():
    from datetime import date

    from vigilia.ml.synthetic.timeline import build_calendar
    from vigilia.ml.synthetic.typologies import Scheduler
    return Scheduler(build_calendar(date(2024, 1, 1), 3))


def _local_hour(cal, ts):
    return int((ts - cal.day0_utc) % 86400 // 3600)


def test_fits_follows_the_rail_hours_and_days(sched):
    from vigilia.ml.synthetic.timeline import HOUR_PROFILES
    cal = sched.cal
    day = int(np.flatnonzero(cal.business)[5])
    for ch in (CH["ach"], CH["p2p"], CH["wire_domestic"]):
        for h in range(24):
            ts = int(cal.to_ts(day, h * 3600))
            assert sched.fits(ts, ch) == (HOUR_PROFILES[ch][h] > 0)
    weekend = int(np.flatnonzero(~cal.business)[0])
    assert not sched.fits(int(cal.to_ts(weekend, 6 * 3600)), CH["ach"])
    assert not sched.fits(int(cal.day0_utc) - 10, CH["p2p"])


def test_send_moves_pieces_into_the_rail_hours(sched, rng):
    from vigilia.ml.synthetic.timeline import HOUR_PROFILES
    f = object.__new__(PatternFactory)
    f.person_accts = {1, 2}
    f.sched = sched
    cal = sched.cal
    day = int(np.flatnonzero(cal.business)[10])
    p = _Pattern("pass_through", [1])
    for k in range(200):
        # 17:50 local: ACH pieces after 18:00, or ones moved to P2P, would be off-profile.
        ts = int(cal.to_ts(day, 17 * 3600 + 50 * 60))
        f.send(p, rng, ts, 1, 2 if k % 2 else 99, 6_000_00, CH["ach"], "out")
    assert p.rows
    for t, _s, _d, _c, ch, _r in p.rows:
        assert HOUR_PROFILES[ch][_local_hour(cal, t)] > 0 and sched.fits(t, ch)
        assert t >= int(cal.to_ts(day, 17 * 3600 + 50 * 60))  # never earlier than the payment


def test_pick_day_avoids_disallowed_days_and_monday_pileup(sched, rng):
    cal = sched.cal
    dows = []
    for _ in range(500):
        ts = sched.pick_day(rng, 0, 60, CH["ach"])
        assert ts is not None
        assert sched.fits(ts, CH["ach"])
        d = sched.day_of(ts)
        assert cal.business[d]
        dows.append(int(cal.dow[d]))
    counts = np.bincount(dows, minlength=7)
    assert counts[5] == 0 and counts[6] == 0
    assert counts[0] < 1.8 * counts[1]


def test_same_day_after_stays_on_or_after_ts_and_on_profile(sched, rng):
    from vigilia.ml.synthetic.timeline import HOUR_PROFILES
    cal = sched.cal
    day = int(np.flatnonzero(cal.business)[4])
    ts0 = int(cal.to_ts(day, 10 * 3600))
    for _ in range(50):
        t = sched.same_day_after(rng, ts0, CH["p2p"])
        assert t is not None and t >= ts0
        assert sched.fits(t, CH["p2p"])
        assert HOUR_PROFILES[CH["p2p"]][_local_hour(cal, t)] > 0
    late = int(cal.to_ts(day, 23 * 3600 + 59 * 60))
    t_late = sched.same_day_after(rng, late, CH["ach"])
    assert t_late is not None and t_late >= late and sched.fits(t_late, CH["ach"])


def test_resolve_channel_enforces_rail_semantics(rng):
    f = object.__new__(PatternFactory)
    f.person_accts = {1, 2}
    f.biz_accts = {3, 4, 5}
    f.ext_biz_accts = {5}
    assert f.resolve_channel(rng, 3, 4, CH["p2p"], 50_000) == CH["ach"]
    assert f.resolve_channel(rng, 1, 5, CH["p2p"], 50_000) == CH["ach"]
    assert f.resolve_channel(rng, 5, 1, CH["p2p"], 50_000) == CH["ach"]
    assert f.resolve_channel(rng, 1, 3, CH["wire_domestic"], 500_000) == CH["ach"]
    assert f.resolve_channel(rng, 3, 1, CH["wire_domestic"], 500_000) == CH["ach"]
    assert f.resolve_channel(rng, 1, 2, CH["p2p"], typologies.P2P_MAX_CENTS + 100) == CH["ach"]


def test_actor_pools_and_counterparty_mix(tiny_ctx, rng):
    world = tiny_ctx.world
    f = PatternFactory(world, 5)
    assert len(f.mules) >= int(0.08 * len(world.individual_index()))
    assert len(f.fronts) >= int(0.15 * len(world.corporate_index()))
    corp_dests = [f.foreign_dest(rng, src_is_corp=True) for _ in range(40)]
    assert all(d in f.ext_biz_accts for d in corp_dests)
    corp_sources = [f.outside_source(rng, dst_is_corp=True) for _ in range(100)]
    biz_share = sum(1 for s in corp_sources if s in f.ext_biz_accts) / len(corp_sources)
    assert biz_share > 0.5


def test_individual_everyday_ext_covers_ach_wires_cash_and_p2p(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import P2P_LIMIT_CENTS, TxBuffer, _individual_everyday_ext
    world = tiny_ctx.world
    buf = TxBuffer()
    for i in tiny_ctx.ind_idx:
        lo, hi = world.active_range(int(i))
        chk = int(world.account_id(int(i), SLOT_CHECKING))
        prev_chunks = len(buf.days)
        _individual_everyday_ext(tiny_ctx, int(i), buf, 11, _act(world, i), chk)
        if len(buf.days) > prev_chunks:
            added = np.concatenate(buf.days[prev_chunks:])
            assert added.min() >= lo and added.max() < hi
    df = _rows(buf)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    assert ((df["channel"] == CH["ach"]) & df["src"].isin(checking)).any()
    assert ((df["channel"] == CH["wire_domestic"]) & df["src"].isin(checking) & df["dst"].isin(checking)).any()
    assert ((df["channel"] == CH["wire_international"]) & df["src"].isin(checking)).any()
    cash = df[df["channel"] == CH["cash_deposit"]]
    assert len(cash) and cash["cents"].between(50_000, 1_400_000).all()
    assert (df.loc[df["channel"] == CH["p2p"], "cents"] <= P2P_LIMIT_CENTS).all()


def test_corporate_everyday_ext_covers_cash_wires_and_withdrawals(tiny_ctx):
    from vigilia.ml.synthetic.behaviour import TxBuffer, _corporate_everyday_ext
    world = tiny_ctx.world
    rev = np.full(world.cal.n_days, 80_000.0)
    buf = TxBuffer()
    for i in tiny_ctx.corp_idx:
        op = int(world.account_id(int(i), SLOT_OPERATING))
        _corporate_everyday_ext(tiny_ctx, int(i), buf, 11, _act(world, i), op, rev, True)
    df = _rows(buf)
    checking = set(world.account_id(tiny_ctx.ind_idx, SLOT_CHECKING).tolist())
    assert (df["channel"] == CH["cash_deposit"]).any()
    assert ((df["channel"] == CH["wire_domestic"]) & df["dst"].isin(checking)).any()
    assert ((df["channel"] == CH["ach"]) & df["dst"].isin(checking)).any()
    assert (df["channel"] == CH["cash_withdrawal"]).any()
