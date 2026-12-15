"""Laundering typologies, injected into the simulated world after normal behaviour.

Each pattern instance is a small story carried out by existing customers of
the bank (mules, front companies) and outside counterparties. Laundering is
hidden inside normal behaviour on purpose:

- actors are ordinary customers who keep all their normal activity;
- every pattern transaction uses a channel, rounding habit and hour-of-day
  profile that normal customers also use;
- the defining signal of each typology is structural or temporal (several
  deposits just under a threshold, money leaving within hours of arriving,
  chains and cycles, many-to-one-to-many), not a single column.

Milestone 1 typologies: structuring, rapid pass-through, layering / cycles,
fan-in / fan-out. Every parameter is marked with its source or "assumption".
Sources for the typology shapes: FATF, "Money Laundering and Terrorist
Financing Typologies" reports, and FinCEN SAR activity reviews (structuring,
funnel accounts, rapid movement of funds).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from . import ids
from .amounts import apply_rounding, atm_cents
from .timeline import CH, CHANNELS, HOUR_PROFILES, Calendar, sample_seconds
from .world import (
    CORPORATE,
    FINANCE_CENTRES,
    INDUSTRIES,
    REMIT_CORRIDORS,
    SLOT_CHECKING,
    SLOT_OPERATING,
    STREAM_PATTERNS,
    TRADE_PARTNERS,
    World,
    _weights,
    pool_country,
)

TYPOLOGIES = ("structuring", "pass_through", "layering", "fan_in_out")
# Mix by pattern count (assumption; FinCEN SAR filings are dominated by
# structuring and funnel / rapid-movement activity).
TYPOLOGY_P = np.array([0.25, 0.25, 0.20, 0.30])

CTR_THRESHOLD_CENTS = 10_000 * 100  # 31 CFR 1010.311 currency transaction report
P2P_MAX_CENTS = 2_500 * 100  # single P2P payment limit, assumption (see PatternFactory.p2p_ok)

# Camouflage by splitting (generator 1.1). Launderers keep each payment the
# size of an ordinary payment on that rail and send several in a burst rather
# than one conspicuous lump (FATF money-mule guidance; FinCEN advisories on
# funnel accounts describe many modest transfers). A pattern payment larger
# than SPLIT_TRIGGER x the piece median is sent as several pieces drawn from
# lognormal(median, sigma), all inside SPLIT_WINDOW_S of the original time.
# Medians sit near the upper quartile of licit traffic on each rail in the dev
# preset (assumption, chosen so size alone stays a weak signal). The burst of
# parallel edges is a structural signal a graph model can learn; a
# per-transaction model cannot see it.
PIECE = {
    CH["p2p"]: (180.0, 0.85),
    CH["ach"]: (850.0, 0.9),
    CH["wire_domestic"]: (3_000.0, 0.9),
    CH["wire_international"]: (900.0, 0.85),
}
SPLIT_TRIGGER = 2.0
MAX_PIECES = 10
SPLIT_WINDOW_S = 40 * 60

PERSON_ACH_KEEP = 0.20
# Actor reuse: each pick prefers actors used less often, weight
# 1 / (1 + uses)^REUSE_POWER. Mule accounts are churned quickly in practice
# (FATF money-mule guidance); without this, a few actors carried most
# patterns and a model could learn the actors rather than the typology.
REUSE_POWER = 2.0

# Destination countries for laundered money leaving the country. A mix of
# finance centres, trade partners and remittance corridors (assumption): all
# three also receive legitimate flows in normal behaviour, so country alone
# is not a label.
_DEST = {**{k: v * 1.0 for k, v in FINANCE_CENTRES.items()},
         **{k: v * 0.5 for k, v in TRADE_PARTNERS.items()},
         **{k: v * 0.4 for k, v in REMIT_CORRIDORS.items()}}


@dataclass
class Scheduler:
    """Places pattern transactions in time, respecting each channel's
    settlement days and hour-of-day profile (the same ones normal traffic uses)."""

    cal: Calendar
    next_ok: dict = field(init=False)

    def __post_init__(self) -> None:
        n = self.cal.n_days
        self.next_ok = {}
        for ch in range(len(CHANNELS)):
            ok = self.cal.allowed_days(ch)
            nxt = np.full(n + 1, n, dtype=np.int64)
            for d in range(n - 1, -1, -1):
                nxt[d] = d if ok[d] else nxt[d + 1]
            self.next_ok[ch] = nxt

    def day_of(self, ts: int) -> int:
        return int((ts - self.cal.day0_utc) // 86400)

    def on_day(self, rng: np.random.Generator, day: int, ch: int) -> int | None:
        d = int(self.next_ok[ch][min(max(day, 0), self.cal.n_days)])
        if d >= self.cal.n_days:
            return None
        return int(self.cal.to_ts(d, sample_seconds(rng, np.array([ch]))[0]))

    def pick_day(self, rng: np.random.Generator, lo: int, hi: int, ch: int) -> int | None:
        lo = max(0, lo)
        hi = min(self.cal.n_days, hi)
        if hi <= lo:
            return None
        allowed = np.flatnonzero(self.cal.allowed_days(ch)[lo:hi]) + lo
        if not len(allowed):
            return self.on_day(rng, lo, ch)
        d = int(rng.choice(allowed))
        return int(self.cal.to_ts(d, sample_seconds(rng, np.array([ch]))[0]))

    def same_day_after(self, rng: np.random.Generator, ts0: int, ch: int) -> int | None:
        d = self.day_of(ts0)
        if 0 <= d < self.cal.n_days and int(self.next_ok[ch][d]) == d:
            for _ in range(8):
                cand = int(self.cal.to_ts(d, sample_seconds(rng, np.array([ch]))[0]))
                if cand >= ts0:
                    return cand
        return self.after(rng, ts0 - 1, 0, 0, ch)

    def fits(self, ts: int, ch: int) -> bool:
        """True when `ts` falls on a day and in an hour that channel `ch` uses
        in normal traffic (settlement calendar and hour-of-day profile)."""
        d = self.day_of(ts)
        if d < 0 or d >= self.cal.n_days or int(self.next_ok[ch][d]) != d:
            return False
        hour = int((ts - self.cal.day0_utc) % 86400 // 3600)
        return bool(HOUR_PROFILES[ch][hour] > 0)

    def after(self, rng: np.random.Generator, ts0: int, min_h: float, max_h: float, ch: int) -> int | None:
        """A time roughly `min_h`-`max_h` hours after ts0 (strictly later),
        moved to the channel's next settlement day when needed."""
        target = ts0 + int(rng.uniform(min_h, max_h) * 3600)
        day = self.day_of(target)
        for attempt in range(8):
            d = int(self.next_ok[ch][min(max(day, 0), self.cal.n_days)])
            if d >= self.cal.n_days:
                return None
            ts = int(self.cal.to_ts(d, sample_seconds(rng, np.array([ch]))[0]))
            if ts > ts0:
                return ts
            if attempt >= 2:
                day = d + 1
        return None


@dataclass
class _Pattern:
    typology: str
    actors: list
    rows: list = field(default_factory=list)  # (ts, src, dst, cents, channel, role)

    def add(self, ts, src, dst, cents, ch, role: str) -> None:
        if ts is not None and cents > 0:
            self.rows.append((int(ts), int(src), int(dst), int(cents), int(ch), role))


class PatternFactory:
    """Builds pattern instances one at a time from a shared, deterministic state."""

    def __init__(self, world: World, seed: int):
        self.w = world
        self.seed = seed
        self.sched = Scheduler(world.cal)
        self.key = world.key
        self.n_ext = 0
        self.ext_rows: list[tuple[int, int, str]] = []  # (ns, idx, country)
        rng = ids.rng_for(seed, STREAM_PATTERNS, 0)
        ind, corp = world.individual_index(), world.corporate_index()
        w_ind = np.array([1.0, 1.4, 2.0])[world.risk_tier[ind]]
        self.mules = rng.choice(ind, size=max(3, int(0.08 * len(ind))), replace=False, p=w_ind / w_ind.sum())
        cash_int = np.array([x[2] for x in INDUSTRIES])[world.industry[corp]]
        w_corp = 1.0 + 1.0 * cash_int + 0.5 * (world.risk_tier[corp] == 2)
        n_front = min(len(corp), max(2, int(0.15 * len(corp))))
        self.fronts = rng.choice(corp, size=n_front, replace=False, p=w_corp / w_corp.sum()) if n_front else corp
        self.dest_codes, self.dest_p = _weights(_DEST)
        self.uses = np.zeros(world.n, dtype=np.int64)
        self.person_accts: set[int] = set()
        self.biz_accts: set[int] = set()
        self.ext_biz_accts: set[int] = set()

    # ---- helpers --------------------------------------------------------------------

    def acct(self, cust: int) -> int:
        corp = self.w.ctype[cust] == CORPORATE
        a = int(self.w.account_id(cust, SLOT_OPERATING if corp else SLOT_CHECKING))
        if corp:
            self.biz_accts.add(a)
        else:
            self.person_accts.add(a)
        return a

    def fresh_ext(self, country: str = "US") -> int:
        idx = self.n_ext
        self.n_ext += 1
        self.ext_rows.append((ids.NS_PATTERN_EXT, idx, country))
        a = int(ids.make_ids(self.key, ids.NS_PATTERN_EXT, idx))
        self.person_accts.add(a)
        return a

    def pool_person(self, rng) -> int:
        idx = int(rng.integers(0, self.w.pools.persons))
        self.ext_rows.append((ids.NS_EXT_PERSON, idx, ""))
        a = int(ids.make_ids(self.key, ids.NS_EXT_PERSON, idx))
        self.person_accts.add(a)
        return a

    def pool_business(self, rng, foreign: bool | None = None) -> int:
        for _ in range(50):
            idx = int(rng.integers(0, self.w.pools.businesses))
            c = pool_country(self.key, ids.NS_EXT_BUSINESS, np.array([idx]))[0]
            if foreign is None or (c != "US") == foreign:
                break
        self.ext_rows.append((ids.NS_EXT_BUSINESS, idx, ""))
        a = int(ids.make_ids(self.key, ids.NS_EXT_BUSINESS, idx))
        self.biz_accts.add(a)
        self.ext_biz_accts.add(a)
        return a

    def foreign_dest(self, rng, src_is_corp: bool = False) -> int:
        if src_is_corp or rng.random() < 0.25:
            return self.pool_business(rng, foreign=True)
        return self.fresh_ext(str(rng.choice(self.dest_codes, p=self.dest_p)))

    def outside_source(self, rng, dst_is_corp: bool = False, allow_foreign: bool = True) -> int:
        u = rng.random()
        if dst_is_corp:
            if u < 0.70:
                return self.pool_business(rng, foreign=bool(allow_foreign and rng.random() < 0.20))
            if u < 0.90:
                return self.pool_person(rng)
            return self.fresh_ext("US")
        if u < 0.45:
            return self.pool_person(rng)
        if u < 0.75:
            return self.fresh_ext("US")
        return self.pool_business(rng, foreign=bool(allow_foreign and rng.random() < 0.10))

    def resolve_channel(self, rng, src: int, dst: int, ch: int, cents: float = 0.0) -> int:
        s, d = int(src), int(dst)
        biz = getattr(self, "biz_accts", ())
        ebiz = getattr(self, "ext_biz_accts", ())
        pers = self.person_accts
        if ch == CH["p2p"]:
            if (s in biz and d in biz) or (s in ebiz and d in pers) or (s in pers and d in ebiz):
                ch = CH["ach"]
            elif s in biz and d in pers and rng.random() < 0.70:
                ch = CH["ach"]
        elif ch == CH["ach"] and s in pers and d in pers and rng.random() >= PERSON_ACH_KEEP:
            ch = CH["p2p"]
        elif ch == CH["wire_domestic"]:
            if (s in pers and s not in biz and d in biz and d not in ebiz) or (
                s in biz and s not in ebiz and d in pers and d not in biz
            ):
                ch = CH["ach"]
        return self.p2p_ok(ch, cents) if cents > 0 else ch

    def pick_alive(self, rng, pool: np.ndarray, span_days: int, k: int = 1) -> tuple[np.ndarray, int] | None:
        """k distinct actors from `pool` all open for a whole window of
        `span_days`, and a start day inside that window."""
        cal = self.w.cal
        for _ in range(40):
            if len(pool) < k:
                return None
            w = 1.0 / (1.0 + self.uses[pool]) ** REUSE_POWER
            who = rng.choice(pool, size=k, replace=False, p=w / w.sum())
            lo = int(np.max(np.maximum(self.w.onboard_day[who], 0)))
            hi = int(np.min(self.w.close_day[who])) - span_days
            hi = min(hi, cal.n_days - span_days)
            if hi > lo:
                self.uses[who] += 1
                return who, int(rng.integers(lo, hi))
        return None

    def monthly_flow(self, actors) -> float:
        """Typical monthly money through the smallest of `actors`, in USD:
        income / 12 for individuals, revenue for corporates. Launderers keep
        amounts plausible for the account's profile (FATF money-mule and
        trade-based ML guidance), so pattern sizes scale with it."""
        a = np.atleast_1d(np.asarray(actors, dtype=np.int64))
        size = self.w.size[a].astype(float)
        flow = np.where(self.w.ctype[a] == CORPORATE, size, size / 12)
        return float(np.clip(flow.min(), 1_500, 400_000))

    @staticmethod
    def p2p_ok(ch: int, cents: float) -> int:
        """P2P rails cap single payments at a few thousand dollars a day
        (assumption, typical Zelle-style limits); bigger ones go by ACH."""
        return CH["ach"] if ch == CH["p2p"] and cents > P2P_MAX_CENTS else ch

    def amount(self, rng, cents: float, ch: int) -> int:
        style = {CH["p2p"]: "p2p", CH["cash_deposit"]: "cash", CH["cash_withdrawal"]: "cash"}.get(ch, "invoice")
        return int(apply_rounding(rng, np.array([max(int(cents), 100)]), style)[0])

    def pieces(self, rng, cents: int, ch: int) -> list[int]:
        """Split one payment into ordinary-sized pieces (see PIECE). The
        pieces never add up to more than `cents`, so a hop never forwards
        more than it received."""
        cents = int(cents)
        if ch not in PIECE or cents <= 0:
            return [cents]
        median, sigma = PIECE[ch]
        if cents <= SPLIT_TRIGGER * median * 100:
            return [cents]
        out, left = [], cents
        while left > 0 and len(out) < MAX_PIECES - 1:
            want = median * 100 * float(np.exp(sigma * rng.standard_normal()))
            piece = min(self.amount(rng, want, ch), left)
            if left - piece < 0.25 * median * 100:  # do not leave a tiny tail
                break
            out.append(piece)
            left -= piece
        if left > 0:
            if len(out) == MAX_PIECES - 1:  # too big for the cap: spread the rest evenly
                extra = left // MAX_PIECES
                out = [x + extra for x in out]
                left -= extra * len(out)
            out.append(left)
        return out

    def send(self, p: _Pattern, rng, ts, src, dst, cents, ch, role: str) -> None:
        if ts is None:
            return
        orig_ch = ch
        ch = self.resolve_channel(rng, src, dst, ch)
        parts = self.pieces(rng, cents, ch)
        offs = np.sort(rng.integers(0, SPLIT_WINDOW_S, size=len(parts)))
        offs[0] = 0
        for off, c in zip(offs, parts, strict=True):
            piece_ch = self.p2p_ok(ch, c)
            t = int(ts) + int(off)
            if piece_ch != orig_ch and hasattr(self.sched, "same_day_after"):
                t = self.sched.same_day_after(rng, t, piece_ch)
            elif not self.sched.fits(t, piece_ch):
                t = self.sched.after(rng, t - 1, 0, 0, piece_ch)
            p.add(t, src, dst, c, piece_ch, role)

    # ---- typologies -------------------------------------------------------------------

    def structuring(self, rng) -> _Pattern | None:
        corp = bool(rng.random() < 0.35 and len(self.fronts))
        pick = self.pick_alive(rng, self.fronts if corp else self.mules, 60)
        if pick is None:
            return None
        (actor,), start = pick
        p = _Pattern("structuring", [int(actor)])
        a = self.acct(actor)
        n_dep = int(rng.integers(4, 11))
        span = int(rng.integers(n_dep + 2, n_dep * 3 + 2))
        allowed = np.flatnonzero(self.w.cal.allowed_days(CH["cash_deposit"])[start:start + span]) + start
        if len(allowed) < n_dep:
            allowed = np.arange(start, start + span)
        days = np.sort(rng.choice(allowed, size=n_dep, replace=False))
        branch = int(self.w.home_branch[actor])
        total = 0
        for d in days:
            dollars = 9_850 - 6_850 * rng.beta(1.1, 1.6)
            cents = min(self.amount(rng, dollars * 100, CH["cash_deposit"]), CTR_THRESHOLD_CENTS - 100)
            br = branch if rng.random() < 0.4 else int(rng.integers(0, self.w.pools.branches))
            ts = self.sched.on_day(rng, int(d), CH["cash_deposit"])
            p.add(ts, self.w.cash_id(br), a, cents, CH["cash_deposit"], "placement")
            total += cents if ts is not None else 0
        if not p.rows:
            return None
        last = max(r[0] for r in p.rows)
        moved = total * rng.uniform(0.8, 0.97)
        parts = rng.dirichlet(np.full(int(rng.integers(2, 6)), 3.0)) * moved
        t = last
        for part in parts:
            ch = int(rng.choice([CH["wire_international"], CH["wire_domestic"], CH["ach"], CH["p2p"]],
                                p=[0.08, 0.12, 0.60, 0.20]))
            if ch == CH["wire_international"]:
                dst = self.foreign_dest(rng, src_is_corp=corp)
            elif corp:
                dst = self.acct(int(rng.choice(self.fronts))) if rng.random() < 0.25 else self.pool_business(rng, foreign=False)
            else:
                dst = self.acct(int(rng.choice(self.mules))) if rng.random() < 0.3 else self.outside_source(rng, dst_is_corp=False)
            ch = self.resolve_channel(rng, a, dst, ch, part)
            t2 = self.sched.after(rng, t, 12, 120, ch)
            self.send(p, rng, t2, a, dst, self.amount(rng, part, ch), ch, "exit")
            t = t2 or t
        return p

    def pass_through(self, rng) -> _Pattern | None:
        corp = bool(rng.random() < 0.35 and len(self.fronts))
        pick = self.pick_alive(rng, self.fronts if corp else self.mules, 150)
        if pick is None:
            return None
        (actor,), start = pick
        p = _Pattern("pass_through", [int(actor)])
        a = self.acct(actor)
        t_day = start
        median = self.monthly_flow(actor) * 0.20
        for _ in range(int(rng.integers(2, 7))):
            n_in = int(rng.integers(1, 4))
            ins_total, last_in = 0, None
            for _k in range(n_in):
                raw = median / n_in * 100 * np.exp(0.7 * rng.standard_normal())
                src = self.outside_source(rng, dst_is_corp=corp, allow_foreign=False)
                raw_ch = int(rng.choice([CH["ach"], CH["p2p"], CH["wire_domestic"]], p=[0.72, 0.20, 0.08]))
                ch = self.resolve_channel(rng, src, a, raw_ch, raw)
                cents = self.amount(rng, raw, ch)
                ts = self.sched.pick_day(rng, t_day, t_day + 3, ch)
                before = len(p.rows)
                self.send(p, rng, ts, src, a, cents, ch, "in")
                if len(p.rows) > before:
                    ins_total += sum(r[3] for r in p.rows[before:])
                    row_max = max(r[0] for r in p.rows[before:])
                    last_in = row_max if last_in is None else max(last_in, row_max)
            if last_in is None:
                break
            out_total = ins_total * rng.uniform(0.90, 0.99)
            parts = rng.dirichlet(np.full(int(rng.integers(1, 4)), 3.0)) * out_total
            left = ins_total
            for part in parts:
                raw_ch = int(rng.choice([CH["wire_domestic"], CH["wire_international"], CH["p2p"], CH["ach"]],
                                        p=[0.12, 0.12, 0.18, 0.58]))
                if raw_ch == CH["wire_international"]:
                    dst = self.foreign_dest(rng, src_is_corp=corp)
                elif corp:
                    dst = self.acct(int(rng.choice(self.fronts))) if rng.random() < 0.25 else self.outside_source(
                        rng, dst_is_corp=True, allow_foreign=False)
                else:
                    dst = self.acct(int(rng.choice(self.mules))) if rng.random() < 0.25 else self.outside_source(
                        rng, dst_is_corp=False, allow_foreign=False)
                ch = self.resolve_channel(rng, a, dst, raw_ch, part)
                cents = min(self.amount(rng, part, ch), left)
                if cents <= 0:
                    break
                left -= cents
                self.send(p, rng, self.sched.after(rng, last_in, 2, 48, ch), a, dst, cents, ch, "out")
            t_day = self.sched.day_of(last_in) + int(rng.integers(3, 21))
        return p if len(p.rows) >= 2 else None

    def layering(self, rng) -> _Pattern | None:
        k = int(rng.integers(3, 8))
        n_corp = min(int(rng.integers(1, k + 1)), len(self.fronts))
        pool_size_ok = len(self.mules) >= k - n_corp
        if not pool_size_ok:
            return None
        rounds = int(rng.integers(1, 4))
        span = 30 * rounds + 20
        pc = self.pick_alive(rng, self.fronts, span, n_corp) if n_corp else (np.zeros(0, int), None)
        pm = self.pick_alive(rng, self.mules, span, k - n_corp) if k - n_corp else (np.zeros(0, int), None)
        if pc is None or pm is None:
            return None
        chain = np.r_[pc[0], pm[0]].astype(int)
        rng.shuffle(chain)
        cal = self.w.cal
        lo = int(np.max(np.maximum(self.w.onboard_day[chain], 0)))
        hi = min(int(np.min(self.w.close_day[chain])), cal.n_days) - span
        if hi <= lo:
            return None
        start = int(rng.integers(lo, hi))
        cycle = rng.random() < 0.4
        p = _Pattern("layering_cycle" if cycle else "layering", [int(c) for c in chain])
        accts = [self.acct(c) for c in chain]
        median = self.monthly_flow(chain) * 0.18
        first_is_corp = bool(self.w.ctype[chain[0]] == CORPORATE)
        last_cust = chain[0] if cycle else chain[-1]
        last_is_corp = bool(self.w.ctype[last_cust] == CORPORATE)
        src_foreign = bool(first_is_corp and rng.random() < 0.4)
        src = self.pool_business(rng, foreign=src_foreign)
        sink = self.foreign_dest(rng, src_is_corp=last_is_corp)
        day = start
        for _ in range(rounds):
            amt = median * 100 * np.exp(0.6 * rng.standard_normal())
            ch = CH["wire_international"] if src_foreign else (
                CH["wire_domestic"] if first_is_corp else CH["ach"])
            ts = self.sched.pick_day(rng, day, day + 4, ch)
            prev = self.amount(rng, amt, ch)
            self.send(p, rng, ts, src, accts[0], prev, ch, "in")
            if ts is None:
                break
            hops = list(zip(accts[:-1], accts[1:], strict=True)) + ([(accts[-1], accts[0])] if cycle else [])
            for s, d in hops:
                amt *= 1 - rng.uniform(0.005, 0.03)
                raw_ch = int(rng.choice([CH["wire_domestic"], CH["ach"], CH["p2p"]], p=[0.20, 0.55, 0.25]))
                ch = self.resolve_channel(rng, s, d, raw_ch, amt)
                t2 = self.sched.after(rng, ts, 1, 72, ch)
                prev = min(self.amount(rng, amt, ch), prev)
                self.send(p, rng, t2, s, d, prev, ch, "hop")
                ts = t2 or ts
            last = accts[0] if cycle else accts[-1]
            amt *= 1 - rng.uniform(0.005, 0.03)
            ch = CH["wire_international"] if rng.random() < 0.5 else CH["ach"]
            out_to = sink if ch == CH["wire_international"] else self.pool_business(rng, foreign=False)
            ch = self.resolve_channel(rng, last, out_to, ch, amt)
            self.send(p, rng, self.sched.after(rng, ts, 2, 96, ch), last, out_to,
                      min(self.amount(rng, amt, ch), prev), ch, "exit")
            day = self.sched.day_of(ts) + int(rng.integers(10, 30))
        return p if len(p.rows) >= 3 else None

    def fan_in_out(self, rng) -> _Pattern | None:
        corp = bool(rng.random() < 0.25 and len(self.fronts))
        pick = self.pick_alive(rng, self.fronts if corp else self.mules, 60)
        if pick is None:
            return None
        (actor,), start = pick
        p = _Pattern("fan_in_out", [int(actor)])
        a = self.acct(actor)
        n_send = int(rng.integers(6, 21))
        in_span = int(rng.integers(3, 15))
        senders = []
        for _ in range(n_send):
            u = rng.random()
            if u < 0.2:
                senders.append(self.acct(int(rng.choice(self.mules))))
            elif u < 0.5:
                senders.append(self.pool_person(rng))
            else:
                senders.append(self.fresh_ext("US"))
        total, last = 0, None
        for s in senders:
            for _ in range(int(rng.integers(1, 3))):
                raw_ch = CH["p2p"] if rng.random() < 0.55 else CH["ach"]
                raw = 140 * 100 * np.exp(0.85 * rng.standard_normal())
                ch = self.resolve_channel(rng, s, a, raw_ch, raw)
                cents = self.amount(rng, raw, ch)
                ts = self.sched.pick_day(rng, start, start + in_span, ch)
                before = len(p.rows)
                self.send(p, rng, ts, s, a, cents, ch, "in")
                if len(p.rows) > before:
                    total += sum(r[3] for r in p.rows[before:])
                    row_max = max(r[0] for r in p.rows[before:])
                    last = row_max if last is None else max(last, row_max)
        if last is None:
            return None
        remaining = total * rng.uniform(0.85, 0.98)
        left_total = total
        t = last
        transfer_share = 0.55 if corp else 0.42
        card_share = 0.35 if corp else 0.42
        cash_share = 0.10 if corp else 0.16
        for part in rng.dirichlet(np.full(int(rng.integers(2, 7)), 3.0)) * remaining * transfer_share:
            raw_ch = int(rng.choice([CH["p2p"], CH["ach"], CH["wire_domestic"], CH["wire_international"]],
                                    p=[0.30, 0.45, 0.15, 0.10]))
            if raw_ch == CH["wire_international"]:
                dst = self.foreign_dest(rng, src_is_corp=corp)
            elif corp:
                dst = self.acct(int(rng.choice(self.fronts))) if rng.random() < 0.2 else self.outside_source(
                    rng, dst_is_corp=True, allow_foreign=False)
            else:
                dst = self.acct(int(rng.choice(self.mules))) if rng.random() < 0.3 else self.outside_source(
                    rng, dst_is_corp=False, allow_foreign=False)
            ch = self.resolve_channel(rng, a, dst, raw_ch, part)
            cents = min(self.amount(rng, part, ch), left_total)
            if cents <= 0:
                break
            before = len(p.rows)
            self.send(p, rng, self.sched.after(rng, t, 6, 120, ch), a, dst, cents, ch, "out")
            left_total -= sum(r[3] for r in p.rows[before:])
        card_left = min(remaining * card_share, float(left_total))
        while card_left > 2_000 and left_total > 2_000:
            cents = min(int(card_left), left_total, int(3_000 * np.exp(0.9 * rng.standard_normal())) + 100)
            m = int(rng.integers(0, self.w.pools.merchants))
            self.ext_rows.append((ids.NS_MERCHANT, m, ""))
            before = len(p.rows)
            p.add(self.sched.after(rng, t, 2, 240, CH["card"]), a, int(ids.make_ids(self.key, ids.NS_MERCHANT, m)),
                  cents, CH["card"], "out")
            spent = sum(r[3] for r in p.rows[before:])
            card_left -= cents
            left_total -= spent
        cash_left = min(remaining * cash_share, float(left_total))
        branch = int(self.w.home_branch[actor])
        while cash_left > 2_000 and left_total >= 2_000:
            cents = min(int(atm_cents(rng, 110, 1)[0]), int(min(cash_left, float(left_total)) // 2000) * 2000)
            if cents < 2_000:
                break
            br = branch if rng.random() < 0.5 else int(rng.integers(0, self.w.pools.branches))
            before = len(p.rows)
            p.add(self.sched.after(rng, t, 2, 240, CH["cash_withdrawal"]), a, self.w.cash_id(br), cents,
                  CH["cash_withdrawal"], "out")
            spent = sum(r[3] for r in p.rows[before:])
            cash_left -= cents
            left_total -= spent
        return p

    def make(self, k: int) -> _Pattern | None:
        rng = ids.rng_for(self.seed, STREAM_PATTERNS, 1, k)
        typ = TYPOLOGIES[int(rng.choice(len(TYPOLOGIES), p=TYPOLOGY_P))]
        return getattr(self, typ)(rng)


def _spread_patterns(world: World, patterns: list[_Pattern], seed: int) -> None:
    if not patterns:
        return
    cal = world.cal
    rng = ids.rng_for(seed, STREAM_PATTERNS, 2)
    allowed = np.array([cal.allowed_days(ch) for ch in range(len(CHANNELS))])
    months = len(cal.month_start)
    totals = np.zeros(months, dtype=np.int64)
    starts = np.zeros(months, dtype=np.int64)
    start_weight = (sum(len(pattern.rows) for pattern in patterns) / len(patterns)) ** 2
    durations = [max(row[0] for row in p.rows) - min(row[0] for row in p.rows) for p in patterns]
    for index in np.argsort(-np.asarray(durations), kind="stable"):
        pattern = patterns[index]
        timestamps = np.array([row[0] for row in pattern.rows])
        channels = np.array([row[4] for row in pattern.rows])
        days = (timestamps - cal.day0_utc) // 86400
        first, last = int(days.min()), int(days.max())
        opens = max(0, int(world.onboard_day[pattern.actors].max()))
        closes = min(cal.n_days, int(world.close_day[pattern.actors].min()))
        shifts = 7 * np.arange(-((first - opens) // 7), (closes - 1 - last) // 7 + 1, dtype=np.int64)
        shifted_days = days + shifts[:, None]
        valid = allowed[channels, shifted_days].all(axis=1)
        shifts, shifted_days = shifts[valid], shifted_days[valid]
        if not len(shifts):
            shifts, shifted_days = np.array([0]), days[None, :]
        counts = np.zeros((len(shifts), months), dtype=np.int64)
        np.add.at(counts, (np.arange(len(shifts))[:, None], cal.month[shifted_days]), 1)
        start_months = cal.month[shifted_days.min(axis=1)]
        row_cost = (counts * (2 * totals + counts)).sum(axis=1)
        cost = row_cost + 2 * start_weight * starts[start_months]
        choice = int(rng.choice(np.flatnonzero(cost == cost.min())))
        totals += counts[choice]
        starts[start_months[choice]] += 1
        seconds = int(shifts[choice]) * 86400
        pattern.rows = [(ts + seconds, *rest) for ts, *rest in pattern.rows]


def inject_patterns(world: World, seed: int, n_normal: int) -> dict:
    """Generate laundering patterns until illicit transactions reach the
    configured share of all transactions. Returns transaction columns (with
    ids, typology, pattern id and role), a pattern table and external accounts."""
    rate = world.cfg.illicit_rate
    target = int(round(rate * n_normal / (1.0 - rate)))
    fac = PatternFactory(world, seed)
    patterns = []
    k, n_tx = 0, 0
    while n_tx < target and k < 50 * max(target, 1):
        p = fac.make(k)
        k += 1
        if p is None or not p.rows:
            continue
        patterns.append(p)
        n_tx += len(p.rows)
    _spread_patterns(world, patterns, seed)
    rows, pat_rows = [], []
    for pid, p in enumerate(patterns):
        for r in p.rows:
            rows.append((*r, pid, p.typology))
        ts = [r[0] for r in p.rows]
        pat_rows.append({"pattern_index": pid, "typology": p.typology, "n_tx": len(p.rows),
                         "start_ts": min(ts), "end_ts": max(ts),
                         "actors": world.customer_ids(np.array(p.actors, dtype=np.int64)).tolist()})
    return _finish(world, fac, rows, pat_rows)


def _finish(world: World, fac: PatternFactory, rows: list, pat_rows: list) -> dict:
    key = world.key
    if rows:
        ts, src, dst, cents, ch, role, pid, typ = (np.array(c) for c in zip(*rows, strict=True))
    else:
        ts = src = dst = cents = pid = np.zeros(0, np.int64)
        ch = np.zeros(0, np.int8)
        role = typ = np.zeros(0, object)
    order = np.lexsort((np.arange(len(ts)), ts))
    pattern_ids = ids.make_ids(key, ids.NS_TX_PATTERNS, np.arange(len(pat_rows)) + (1 << 40))
    tx = {
        "ts": ts[order].astype(np.int64), "src": src[order].astype(np.int64), "dst": dst[order].astype(np.int64),
        "cents": cents[order].astype(np.int64), "channel": ch[order].astype(np.int8),
        "tx_id": ids.make_ids(key, ids.NS_TX_PATTERNS, np.arange(len(ts))),
        "pattern_id": pattern_ids[pid[order].astype(np.int64)] if len(ts) else np.zeros(0, np.int64),
        "typology": typ[order].astype(object), "role": role[order].astype(object),
    }
    patterns = pd.DataFrame(pat_rows)
    if len(patterns):
        patterns.insert(0, "pattern_id", pattern_ids)
        patterns = patterns.drop(columns="pattern_index")
    ext = _externals(key, fac.ext_rows)
    return {"tx": tx, "patterns": patterns, "externals": ext}


def _externals(key: np.uint64, ext_rows: list) -> dict:
    if not ext_rows:
        return {"account_id": np.zeros(0, np.int64), "kind": np.zeros(0, object), "country": np.zeros(0, object)}
    from .world import ext_kind

    ns = np.array([r[0] for r in ext_rows], dtype=np.int64)
    idx = np.array([r[1] for r in ext_rows], dtype=np.int64)
    country = np.array([r[2] for r in ext_rows], dtype=object)
    aid = np.empty(len(ns), dtype=np.int64)
    kind = np.empty(len(ns), dtype=object)
    for n in np.unique(ns):
        m = ns == n
        aid[m] = ids.make_ids(key, int(n), idx[m])
        kind[m] = ext_kind(int(n))
        missing = m & (country == "")
        if missing.any():
            country[missing] = pool_country(key, int(n), idx[missing])
    _, first = np.unique(aid, return_index=True)
    first.sort()
    return {"account_id": aid[first], "kind": kind[first], "country": country[first]}
