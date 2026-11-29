#!/usr/bin/env python3
"""The read for v27 specification #4, tax_loss_reversal_v1.

Declared 2026-11-28 in data/registry/specifications.json; prose and the nine
criteria in docs/V27_SPEC4_TAX_LOSS_REVERSAL.md §⑤ and §⑧.

⚠️ TWO MODES, AND THE DIFFERENCE IS THE WHOLE POINT

  check  (default)  Verifies both inputs against the registry's fingerprints,
                    prints the Referee's status and whether it WOULD authorise
                    a read, and stops. Fetches no price. Computes NO return.
                    Spends NOTHING.

  read              Fetches prices, computes every criterion, prints the
                    verdict, and writes the result as JSON. This is read 4 of
                    K=5 and cannot be undone: anti-deferral means a read
                    specification is never re-read, and no bug found
                    afterwards reopens it.

`read` requires, IN THIS ORDER: both fingerprints matching (exit 5), the
Referee's authorisation (exit 3), QT_TL_CONFIRM_READ=1 (exit 4), and committed
code -- from master when in GitHub Actions (exit 8). Inputs are checked BEFORE
the Referee so a substituted file can never cost a slot, and nothing is
fetched until all of these have passed. After the fetch, a single book ticker
or the benchmark without prices refuses the read before any return is
computed (exit 7).

Revised 2026-11-28 after the integrity review, before any read: buy-and-hold
book (B1), the declared mean/median rule (B2), fetch coverage (B3), criterion
2 per live session (S1), stale exits (S2), position counts (S3), provenance
and price snapshot (S4), and the criterion 8 sensitivity note (S5).

The arithmetic lives in `measure()`, which takes prices as an argument and
fetches nothing, so validate_tax_loss_read.py can prove it on synthetic
prices with no network. Recording the read in the registry is the operator's
commit, as it was for every earlier read; this script prints and writes the
result and does not edit the registry.

DELIBERATE DIFFERENCES FROM run_value_backtest.py, each stated where it acts:
  * an INTERIOR price gap is a day with no trade, not a death (see
    `live_returns`); only the absence of any later price is a delisting;
  * Newey-West is computed WITHIN cycles (`nw_t_within`), as §⑤ declares,
    not across the ten-month gaps between them;
  * criterion 8's bar is the declared 0.0167 itself, not alpha x K/K.
"""
from __future__ import annotations

import csv
import json
import math
import os
import sys
import time

import numpy as np
import pandas as pd

from qt import calendar_time as ct
from qt import guards as gu
from qt import referee as ref
from qt import wrc
import rehearse_tax_loss_availability as reh

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SPEC_ID = "tax_loss_reversal_v1"
REGISTRY = os.environ.get("QT_TL_REGISTRY", "data/registry/specifications.json")
BOOK = os.environ.get("QT_TL_BOOK", "data/events/tax_loss_book.csv")
PANEL = os.environ.get("QT_TL_PANEL", "data/universe/v29_universe_pit.csv")
OUT = os.environ.get("QT_TL_OUT", "data/events/tax_loss_read_v1.json")
PRICES_OUT = os.environ.get("QT_TL_PRICES_OUT", "data/events/tax_loss_read_v1_prices.csv")
CODE_FILES = ("run_tax_loss_read.py", "rehearse_tax_loss_availability.py",
              "qt/calendar_time.py", "qt/wrc.py", "qt/guards.py", "qt/referee.py")
MODE = os.environ.get("QT_TL_MODE", "check").strip().lower()
CONFIRM = os.environ.get("QT_TL_CONFIRM_READ", "").strip() == "1"

# ── declared parameters: registry params of tax_loss_reversal_v1 ──────────
# validate_tax_loss_read.py checks each one against the registry text, so a
# constant that drifts from the declaration fails the suite before any read.
BENCHMARK = "IWM"
COST_BPS = 50.0                    # round trip, once per cycle, full turnover
DELISTING_BASE = -0.30             # base case
DELISTING_SENSITIVITIES = (-0.30, 0.0, -1.0)   # criterion 8 under all three
MIN_SESSIONS = 250                 # criterion 1
MIN_BOOK = 5                       # criterion 2; below this a cycle is flat
NW_LAG = 10                        # criterion 4, within cycle
MIN_T = 2.0                        # criterion 4
MIN_POSITIVE_CYCLES = 7            # criterion 5, of N_CYCLES
N_CYCLES = 10
WRC_BAR = 0.0167                   # criterion 8: the V29 panel's family bar
WRC_BLOCK = 5.0                    # stationary bootstrap on a daily series
WRC_B = 2000
WRC_SEED = 20261128                # fixed so the read is reproducible
PRICE_START = "2015-11-01"
# A position with no actual print in this many sessions up to and including
# the exit could not have been sold there; it is treated as having stopped
# trading at its last print. Five sessions is one trading week: shorter gaps
# are no-trade days in a thin name. Chosen 2026-11-28, before any return.
STALE_SESSIONS = 5


# ── inputs ─────────────────────────────────────────────────────────────────

def read_book(path: str) -> list:
    """Book rows via the csv module. NOT pandas: it turns the ticker NA into
    NaN, and a position that parses as missing is a position that vanishes."""
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        t = (r.get("ticker") or "").strip().upper()
        if not t:
            continue
        out.append({"cycle": int(r["cycle"]), "entry_ts": r["entry_ts"][:10],
                    "exit_ts": r["exit_ts"][:10], "ticker": t})
    return out


def cycles_from_book(rows: list) -> dict:
    """{cycle: {"entry": ts, "exit": ts, "names": [tickers]}}, one per cycle."""
    out = {}
    for r in rows:
        c = out.setdefault(r["cycle"], {"entry": r["entry_ts"], "exit": r["exit_ts"],
                                        "names": []})
        if (c["entry"], c["exit"]) != (r["entry_ts"], r["exit_ts"]):
            raise ValueError(f"cycle {r['cycle']} has more than one entry/exit pair "
                             f"-- the book is malformed, refusing to guess")
        if r["ticker"] not in c["names"]:
            c["names"].append(r["ticker"])
    return out


# ── the arithmetic. Pure: prices in, numbers out. ──────────────────────────

def live_sessions(bench: pd.Series, entry: str, exit_: str) -> pd.DatetimeIndex:
    """Sessions that carry a return while the book is held: strictly after the
    entry close, up to and including the exit close."""
    idx = bench.index
    return idx[(idx > pd.Timestamp(entry)) & (idx <= pd.Timestamp(exit_))]


def position_path(closes: pd.Series, entry: str, sessions: pd.DatetimeIndex):
    """One position's value relative to its entry close, over `sessions`.

    -> {"rel": Series over sessions (price / entry price, forward-filled
        through no-trade days), "stopped_after": index of the last session it
        traded on, or None if it traded to the exit, "exit_is_print": bool},
       or None if the name has no close AT the entry session (it could not
       have been bought).

    ⚠️ DELIBERATE DIFFERENCE from run_value_backtest.py, which reindexes and
    takes pct_change, so a single missing row is charged the delisting return.
    In a $50k ADV universe a day with no row is usually a day with no trade.
    Here a gap is forward-filled UNLESS it runs into the exit: a name with no
    actual print in the last STALE_SESSIONS sessions up to and including the
    exit could not have been sold there, and is treated as having stopped
    trading at its last print. Fixed 2026-11-28 after the integrity review
    (S2): before, a halt spanning the exit was valued at its stale pre-halt
    price, and a ticker that died and was later reused never looked dead,
    because "last close" was taken over the whole fetched series rather
    than over the holding window.
    """
    s = closes.dropna()
    e = pd.Timestamp(entry)
    if e not in s.index or len(sessions) == 0:
        return None
    exit_ = sessions[-1]
    in_window = s[(s.index >= e) & (s.index <= exit_)]
    last = in_window.index.max()
    grid = pd.DatetimeIndex([e]).append(sessions)
    path = s[s.index <= exit_].reindex(s[s.index <= exit_].index.union(grid)).sort_index().ffill().reindex(grid)
    rel = (path / float(path.iloc[0])).iloc[1:]
    after = int((sessions > last).sum())
    stopped = None
    if after >= STALE_SESSIONS:
        stopped = int((sessions <= last).sum()) - 1     # -1: stopped before the first live session
    return {"rel": rel, "stopped_after": stopped, "exit_is_print": after == 0}


def sleeve_values(pos: dict, delisting_return: float) -> np.ndarray:
    """Value of a 1.0 sleeve on each live session, buy-and-hold.

    Trading: price / entry price. After it stopped: frozen at its last value
    times (1 + delisting_return), charged ONCE -- the sleeve does not keep
    falling, it is a loss realised on the day the name disappears."""
    v = pos["rel"].to_numpy(dtype=float).copy()
    k = pos["stopped_after"]
    if k is not None:
        frozen = (v[k] if k >= 0 else 1.0) * (1.0 + delisting_return)
        v[k + 1:] = frozen
    return v


def nw_t_within(groups: list, lag: int = NW_LAG) -> float:
    """Newey-West t of the pooled mean, autocovariances taken WITHIN groups.

    Each group is one cycle's daily excess. The ten-month gap between cycles
    carries no autocorrelation worth modelling, and concatenating cycles would
    let lag-1 pair the last day of one January with the first day of the next
    December (§⑤: "Newey-West, lag 10, within cycle"). With a single group
    this equals qt.calendar_time.newey_west_se's t exactly; the suite checks.
    """
    arrs = [np.asarray(g, dtype=float) for g in groups]
    arrs = [a[np.isfinite(a)] for a in arrs if len(a)]
    allv = np.concatenate(arrs) if arrs else np.array([])
    n = len(allv)
    if n < 3:
        return float("nan")
    mu = allv.mean()
    devs = [a - mu for a in arrs]
    S = float(sum(np.dot(d, d) for d in devs) / n)
    for l in range(1, int(lag) + 1):
        gl = sum(float(np.dot(d[l:], d[:-l])) for d in devs if len(d) > l) / n
        S += 2.0 * (1.0 - l / (lag + 1.0)) * gl
    if not np.isfinite(S) or S <= 0:
        return float("nan")
    return float(mu / math.sqrt(S / n))


def a1_tickers(spec: dict) -> frozenset:
    """The tickers amendment A1 covers, read from the REGISTRY entry.

    A1 (approved 2026-11-29, spec §⑪): two read dispatches (runs 46232895592,
    46233886267) refused because yfinance no longer serves 10 tickers it
    priced at the 2026-11-15 rehearsal, and 2 more fail on CI. The list lives
    in the registry, not in this script, so it is fixed in the dated record
    and editable code cannot widen it.

    Fails closed: an amendments field that is present but malformed raises,
    and the read stops before any price is fetched."""
    out = set()
    a1s = [a for a in (spec.get("amendments") or []) if isinstance(a, dict) and a.get("id") == "A1"]
    # Review N4: a second A1 entry would silently widen the list. Refuse.
    if len(a1s) > 1:
        raise ValueError(f"{len(a1s)} entries claim to be amendment A1; there is exactly one")
    for a in a1s:
        lst = a.get("no_history_tickers")
        if not isinstance(lst, list) or not lst or not all(isinstance(t, str) and t.strip() for t in lst):
            raise ValueError("amendment A1 is present but its no_history_tickers is malformed")
        out |= {t.strip().upper() for t in lst}
    return frozenset(out)


def _a1_position(sessions: pd.DatetimeIndex) -> dict:
    """A1's treatment: held, but stopped before the first live session.

    sleeve_values then freezes it at 1.0 x (1 + delisting_return) from the
    first live session -- the existing death path, no new arithmetic. It
    counts in n_book and never as trading (criterion 2)."""
    return {"rel": pd.Series(1.0, index=sessions), "stopped_after": -1,
            "exit_is_print": False}


def measure_cycles(cycles: dict, closes: dict, bench: pd.Series,
                   delisting_return: float, no_history: frozenset = frozenset()) -> dict:
    """Per-cycle daily series and holding-period numbers under one delisting
    assumption. Flat cycles are REPORTED with zero excess, never dropped.

    🔑 THE BOOK IS BUY-AND-HOLD. Equal weight at the entry close; each name
    then drifts; nothing is traded until the exit (§④: "one round trip a
    year ... nothing is traded in between"). The book's value is the mean of
    its sleeves, and its daily return is V_t / V_{t-1} - 1.

    Fixed 2026-11-28 after the integrity review (B1). The first version used
    qt.calendar_time.portfolio_daily_returns, which resets every name to 1/N
    EVERY DAY. In a microcap universe that daily rebalancing harvests the
    bid-ask bounce: on synthetic prices with no effect at all -- closes
    printing at random on a 4% spread -- it produced +6.8% annualised excess,
    t 4.57 and 10 of 10 positive cycles, clearing seven of nine criteria.

    Cost: 50 bp of the starting capital, taken at entry, so the cycle's net
    return is EXACTLY the mean of the names' gross holding returns minus
    50 bp, and the per-name excesses average to the cycle excess.

    ⚠️ DELIBERATE DIFFERENCE, amendment A1 (2026-11-29): a name in
    `no_history` with no close at entry is NOT dropped as unpriced -- the
    rehearsal priced it at entry, so dropping it would be survivor bias. It
    is held and charged as stopped before the first live session.
    """
    c_frac = COST_BPS / 10_000.0
    out = {}
    for cyc in sorted(cycles):
        c = cycles[cyc]
        sessions = live_sessions(bench, c["entry"], c["exit"])
        pos, unpriced, a1 = {}, [], []
        for t in c["names"]:
            p = position_path(closes[t], c["entry"], sessions) if t in closes else None
            if p is None and t in no_history and len(sessions):
                p = _a1_position(sessions)
                a1.append(t)
            if p is None:
                unpriced.append(t)
            else:
                pos[t] = p
        n = len(pos)
        b = bench.pct_change().reindex(sessions).fillna(0.0)
        rec = {"cycle": cyc, "entry": c["entry"], "exit": c["exit"],
               "n_named": len(c["names"]), "n_book": n,
               "unpriced_at_entry": sorted(unpriced), "a1_charged": sorted(a1),
               "n_sessions": int(len(sessions)), "flat": n < MIN_BOOK}
        if rec["flat"] or len(sessions) == 0:
            rec.update(flat=True, excess_daily=[], book_daily=[], bench_daily=[],
                       book_ret=0.0, bench_ret=0.0, cycle_excess=0.0,
                       per_name_excess=[], per_name_gross=[], delisted=[],
                       stale_exit=[], min_trading_names=0)
            out[cyc] = rec
            continue
        names = sorted(pos)
        V = np.vstack([sleeve_values(pos[t], delisting_return) for t in names])
        trading = np.vstack([np.arange(len(sessions)) <= (pos[t]["stopped_after"]
                             if pos[t]["stopped_after"] is not None else len(sessions))
                             for t in names])
        W = V.mean(axis=0) - c_frac                     # net book value, start 1.0
        prev = np.concatenate([[1.0], W[:-1]])
        net = pd.Series(W / prev - 1.0, index=sessions)
        book_ret = float(W[-1] - 1.0)
        bench_ret = float((1.0 + b).prod() - 1.0)
        gross_hp = V[:, -1] - 1.0
        # Per-name excess net of the same 50 bp, so the per-name and per-cycle
        # medians answer the same net question (can only make 6 and 7 harder).
        per_name = (gross_hp - c_frac - bench_ret).tolist()
        rec.update(excess_daily=(net - b).tolist(), book_daily=net.tolist(),
                   bench_daily=b.tolist(), book_ret=book_ret, bench_ret=bench_ret,
                   cycle_excess=book_ret - bench_ret, per_name_excess=per_name,
                   per_name_gross=gross_hp.tolist(),
                   delisted=[t for t in names if pos[t]["stopped_after"] is not None],
                   stale_exit=[t for t in names if not pos[t]["exit_is_print"]
                               and pos[t]["stopped_after"] is None],
                   min_trading_names=int(trading.sum(axis=0).min()))
        out[cyc] = rec
    return out


def mean_median_agree(values) -> bool:
    """The declared rule's test: mean and median on the same side of zero.
    An empty list cannot agree with anything, so it is False, not vacuous."""
    v = [float(x) for x in values if x is not None and np.isfinite(x)]
    if not v:
        return False
    return bool((np.mean(v) > 0) == (np.median(v) > 0))


def _annualised_excess(book_daily: list, bench_daily: list) -> float:
    return ct.annualized_return(book_daily) - ct.annualized_return(bench_daily)


def _wrc_spa(excess: list) -> tuple:
    """(wrc_p, spa_p) on the pooled daily excess, seeded."""
    x = np.asarray(excess, dtype=float)[:, None]
    p_w, _, _ = wrc.wrc_pvalue(x, B=WRC_B, mean_block=WRC_BLOCK,
                               rng=np.random.default_rng(WRC_SEED))
    p_s, _, _ = wrc.spa_pvalue(x, B=WRC_B, mean_block=WRC_BLOCK,
                               rng=np.random.default_rng(WRC_SEED))
    return float(p_w), float(p_s)


def measure(cycles: dict, closes: dict, bench: pd.Series,
            no_history: frozenset = frozenset()) -> dict:
    """Every criterion of §⑧. Returns the numbers AND the verdict.

    Each bar is reported as cleared or missed, so a near miss reads as a
    near miss. ALL NINE must clear; any single miss is NOT MET.

    `no_history` is amendment A1's list; it reaches every delisting
    sensitivity, so criterion 8 re-prices A1's names at 0% and -100% too.
    """
    base = measure_cycles(cycles, closes, bench, DELISTING_BASE, no_history)
    counted = [r for r in base.values() if not r["flat"]]
    book_d = [x for r in counted for x in r["book_daily"]]
    bench_d = [x for r in counted for x in r["bench_daily"]]
    exc_groups = [r["excess_daily"] for r in counted]
    exc = [x for g in exc_groups for x in g]
    cyc_exc = [base[c]["cycle_excess"] for c in sorted(base)]
    per_name = [x for r in counted for x in r["per_name_excess"]]

    res = {"spec": SPEC_ID, "n_cycles": len(base), "n_counted": len(counted),
           "flat_cycles": [r["cycle"] for r in base.values() if r["flat"]],
           "n_sessions": len(exc), "n_positions": len(per_name),
           "ann_excess": _annualised_excess(book_d, bench_d) if exc else float("nan"),
           "t_nw_within": nw_t_within(exc_groups, NW_LAG),
           "positive_cycles": int(sum(1 for x in cyc_exc if x > 0)),
           "median_per_name": float(np.median(per_name)) if per_name else float("nan"),
           "mean_per_name": float(np.mean(per_name)) if per_name else float("nan"),
           "median_per_cycle": float(np.median(cyc_exc)) if cyc_exc else float("nan"),
           "cycles": [{k: v for k, v in base[c].items()
                       if k not in ("excess_daily", "book_daily", "bench_daily",
                                    "per_name_excess")} for c in sorted(base)]}
    cleared, missed = [], []

    def bar(ok, text):
        (cleared if ok else missed).append(text)

    bar(res["n_sessions"] >= MIN_SESSIONS,
        f"1 measured sessions {res['n_sessions']} vs >= {MIN_SESSIONS}")
    # Criterion 2 is "on EVERY LIVE SESSION": the number of names still
    # trading, per session, not the count bought at entry. Fixed 2026-11-28
    # (review S1): comparing the entry count of non-flat cycles with the same
    # threshold that defines "flat" could never fail.
    min_trading = min((r["min_trading_names"] for r in counted), default=0)
    res["min_trading_names"] = min_trading
    bar(bool(counted) and min_trading >= MIN_BOOK,
        f"2 fewest names trading on any live session {min_trading} vs >= {MIN_BOOK} "
        f"({len(res['flat_cycles'])} flat cycle(s) reported, not dropped)")
    bar(res["ann_excess"] > 0, f"3 annualised excess net {res['ann_excess']:+.4f} vs > 0")
    bar(res["t_nw_within"] >= MIN_T, f"4 NW t (lag {NW_LAG}, within cycle) "
                                     f"{res['t_nw_within']:.2f} vs >= {MIN_T}")
    bar(res["positive_cycles"] >= MIN_POSITIVE_CYCLES,
        f"5 positive cycles {res['positive_cycles']} of {N_CYCLES} vs >= {MIN_POSITIVE_CYCLES}")
    bar(res["median_per_name"] > 0, f"6 median per-name excess {res['median_per_name']:+.4f} vs > 0")
    bar(res["median_per_cycle"] > 0, f"7 median per-cycle excess {res['median_per_cycle']:+.4f} vs > 0")

    # Criterion 8 under all three delisting assumptions; the verdict must be
    # unchanged across them, so it clears only if it clears under every one.
    sens = {}
    for d in DELISTING_SENSITIVITIES:
        m = base if d == DELISTING_BASE else measure_cycles(cycles, closes, bench, d, no_history)
        e = [x for r in m.values() if not r["flat"] for x in r["excess_daily"]]
        if len(e) >= 2:
            pw, ps = _wrc_spa(e)
        else:
            pw = ps = float("nan")
        # Review S2: A1's names never traded in the window; count them apart.
        nd = sum(len(r["delisted"]) - len(r["a1_charged"]) for r in m.values())
        na1 = sum(len(r["a1_charged"]) for r in m.values())
        sens[str(d)] = {"wrc_p": pw, "spa_p": ps, "n_stopped_positions": nd,
                        "n_a1_charged_at_entry": na1,
                        "clears": bool(pw < WRC_BAR and ps < WRC_BAR)}
    res["criterion_8"] = sens
    # Review S5: with no position that stopped trading, the three assumptions
    # are the same series and "unchanged across all three" says nothing.
    # A1's charged names also differ across the three, so they count as
    # informative -- but are named apart (review S2).
    b8 = sens[str(DELISTING_BASE)]
    res["criterion_8_note"] = (
        "sensitivity UNINFORMATIVE: 0 positions stopped trading in their window "
        "and none charged under amendment A1, so all three delisting assumptions "
        "produce the same series (criterion 9 is the declared answer to that)"
        if b8["n_stopped_positions"] == 0 and b8["n_a1_charged_at_entry"] == 0 else
        f"{b8['n_stopped_positions']} position(s) stopped trading in their window; "
        f"{b8['n_a1_charged_at_entry']} charged at entry under amendment A1 because the "
        f"price source no longer serves them")
    c8 = all(v["clears"] for v in sens.values())
    bar(c8, "8 WRC and SPA p < " + str(WRC_BAR) + " under delisting "
            + ", ".join(f"{k}: {v['wrc_p']:.4f}/{v['spa_p']:.4f}" for k, v in sens.items()))

    # Criterion 9: 3, 5 and 7 restated with phantom total losses in each cycle.
    # A phantom has no daily path, so 3 is restated from cycle holding-period
    # returns annualised over the measured sessions; 4 is NOT restated.
    restated = []
    for c in sorted(base):
        r = base[c]
        if r["flat"]:
            restated.append({"cycle": c, "book": 0.0, "bench": 0.0, "excess": 0.0,
                             "phantoms": 0})
            continue
        bk = reh.phantom_restated(r["book_ret"], r["n_book"])
        restated.append({"cycle": c, "book": bk, "bench": r["bench_ret"],
                         "excess": bk - r["bench_ret"],
                         "phantoms": reh.phantom_count(r["n_book"])})
    gb = float(np.prod([1.0 + x["book"] for x in restated]))
    gi = float(np.prod([1.0 + x["bench"] for x in restated]))
    nS = max(res["n_sessions"], 1)
    ann9 = (gb ** (252.0 / nS) if gb > 0 else 0.0) - gi ** (252.0 / nS)
    pos9 = int(sum(1 for x in restated if x["excess"] > 0))
    med9 = float(np.median([x["excess"] for x in restated])) if restated else float("nan")
    res["criterion_9"] = {"ann_excess": ann9, "positive_cycles": pos9,
                          "median_per_cycle": med9,
                          "phantoms_total": int(sum(x["phantoms"] for x in restated)),
                          "cycles": restated}
    bar(ann9 > 0 and pos9 >= MIN_POSITIVE_CYCLES and med9 > 0,
        f"9 with {res['criterion_9']['phantoms_total']} phantoms: ann excess {ann9:+.4f}, "
        f"{pos9} of {N_CYCLES} positive, median {med9:+.4f}")

    # 🔑 THE DECLARED VERDICT RULE beyond the nine bars (§⑦, registry
    # verdict_rule): "if the mean and the median disagree, this specification
    # fails." Missing from the first version (review B2). Interpreted, before
    # any return exists, as: per NAME and per CYCLE, the mean and the median
    # must have the same sign (both > 0, or both <= 0). It can only turn a MET
    # into a NOT MET.
    per_cycle = [base[c]["cycle_excess"] for c in sorted(base)]
    agree_name = mean_median_agree(per_name)
    agree_cycle = mean_median_agree(per_cycle)
    res["mean_per_cycle"] = float(np.mean(per_cycle)) if per_cycle else float("nan")
    res["mean_median_rule"] = {
        "per_name": {"mean": res["mean_per_name"], "median": res["median_per_name"],
                     "agree": bool(agree_name)},
        "per_cycle": {"mean": res["mean_per_cycle"], "median": res["median_per_cycle"],
                      "agree": bool(agree_cycle)},
        "holds": bool(agree_name and agree_cycle)}
    res["cleared"], res["missed"] = cleared, missed
    res["verdict"] = ("MET" if not missed and len(cleared) == 9
                      and res["mean_median_rule"]["holds"] else "NOT MET")
    res["positions"] = {
        "named": sum(r["n_named"] for r in base.values()),
        # Review S1: n_book includes A1's held-but-unpriced names; "priced"
        # must not count them, or full coverage is claimed and it is false.
        "in_book": sum(r["n_book"] for r in base.values()),
        "priced_at_entry": sum(r["n_book"] - len(r["a1_charged"]) for r in base.values()),
        "unpriced_at_entry": sum(len(r["unpriced_at_entry"]) for r in base.values()),
        "a1_charged_at_entry": sum(len(r["a1_charged"]) for r in base.values()),
        "stopped_trading_in_window": sum(len(r["delisted"]) - len(r["a1_charged"])
                                         for r in base.values()),
        "exit_not_an_actual_print": sum(len(r["stale_exit"]) for r in base.values())}
    return res


# ── the network, behind every gate ─────────────────────────────────────────

def _download(yf, chunk) -> dict:
    raw = yf.download(chunk, start=PRICE_START, end="2025-03-01", auto_adjust=True,
                      progress=False, threads=True, group_by="column")
    got = {}
    if raw is None or len(raw) == 0:
        return got
    close = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw[["Close"]]
    if isinstance(close, pd.Series):
        close = close.to_frame(chunk[0])
    if len(chunk) == 1 and list(close.columns) != chunk:
        close.columns = chunk
    for c in close.columns:
        x = pd.to_numeric(close[c], errors="coerce").dropna()
        if len(x):
            x.index = pd.DatetimeIndex(x.index).tz_localize(None).normalize()
            got[str(c)] = x
    return got


def fetch(tickers) -> tuple:
    """(closes_by_ticker, benchmark_closes). Lazy import; only `read` gets here.

    Missing names are RETRIED in smaller batches (review B3): yfinance returns
    an empty frame for a rate-limited chunk and an all-NaN column for a failed
    ticker, and the first version dropped both without a word. Whatever is
    still missing after the retries stays missing, and `missing_prices`
    refuses the read before any return is computed."""
    import yfinance as yf
    need = sorted(set(tickers) | {BENCHMARK})
    out = {}
    for k in range(0, len(need), 100):
        out.update(_download(yf, need[k:k + 100]))
        print(f"  prices {min(k + 100, len(need))}/{len(need)} -- {len(out)} usable")
    for attempt, size in enumerate((20, 1), start=1):
        gap = [t for t in need if t not in out]
        if not gap:
            break
        print(f"  retry {attempt}: {len(gap)} missing, batches of {size}")
        time.sleep(10)
        for k in range(0, len(gap), size):
            out.update(_download(yf, gap[k:k + size]))
    return out, out.get(BENCHMARK)


def missing_prices(cycles: dict, closes: dict, allowed: frozenset = frozenset()) -> list:
    """Every book ticker, and the benchmark, with no price history at all,
    EXCEPT tickers amendment A1 lists (`allowed`), which measure_cycles holds
    and charges instead. The benchmark is never allowed to be missing.

    The rehearsal (run 43671860047) priced 1,359 of 1,359, so ANY other
    missing name on the read is a failed download, not the market. A read
    that went ahead would shrink the books, and the phantom counts with them,
    and print a permanent verdict on a smaller book (review B3)."""
    need = {t for c in cycles.values() for t in c["names"]} | {BENCHMARK}
    return sorted(t for t in need if (t not in closes or closes[t] is None
                                      or len(closes[t].dropna()) == 0)
                  and (t == BENCHMARK or t not in allowed))


def code_refusal(env: dict, porcelain: str) -> "str | None":
    """Why the read must not run from this code, or None.

    Review S4: the workflow could be dispatched from any branch, and the read
    code is not fingerprinted in the registry, so a modified script could
    spend the slot. Two rules: in GitHub Actions only from master; anywhere,
    only from committed code (the result records the commit and the code's
    sha256, which then identify exactly what ran)."""
    if env.get("GITHUB_ACTIONS") == "true" and env.get("GITHUB_REF") != "refs/heads/master":
        return f"read dispatched from {env.get('GITHUB_REF')!r}; reads run only from refs/heads/master"
    if porcelain.strip():
        return "uncommitted changes to the read's code:\n" + porcelain.strip()
    return None


def provenance(receipts: dict) -> dict:
    """What identifies this read after the fact (review S4)."""
    import subprocess
    try:
        sha = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                             text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        sha = None
    # Package metadata, not an import: only `fetch` may bind yfinance.
    from importlib import metadata
    try:
        yfv = metadata.version("yfinance")
    except metadata.PackageNotFoundError:
        yfv = None
    code = {f: gu._canonical_sha256(f) for f in CODE_FILES if os.path.exists(f)}
    # Review S3: amendment A1's list lives in the registry and changes the
    # computation, so the registry the read used is identified too.
    reg_sha = gu._canonical_sha256(REGISTRY) if os.path.exists(REGISTRY) else None
    return {"git_sha": sha, "code_sha256": code, "registry_sha256": reg_sha, "inputs": receipts,
            "yfinance": yfv, "bootstrap": {"B": WRC_B, "block": WRC_BLOCK, "seed": WRC_SEED},
            "price_snapshot": PRICES_OUT}


def snapshot_prices(cycles: dict, closes: dict, bench: pd.Series) -> pd.DataFrame:
    """The closes the read used, entry through exit per cycle, long format, so
    the number can be recomputed after yfinance revises its history."""
    rows = []
    for c in cycles.values():
        lo, hi = pd.Timestamp(c["entry"]), pd.Timestamp(c["exit"])
        for t in c["names"] + [BENCHMARK]:
            x = bench if t == BENCHMARK else closes.get(t)
            if x is None:
                continue
            w = x[(x.index >= lo) & (x.index <= hi)]
            rows.extend((t, d.date().isoformat(), float(v)) for d, v in w.items())
    return pd.DataFrame(rows, columns=["ticker", "date", "close"]).drop_duplicates()


def _jsonable(x):
    if isinstance(x, float) and not np.isfinite(x):
        return None
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_jsonable(v) for v in x]
    return x


def main() -> None:
    if MODE not in ("check", "read"):
        print(f"[tl] QT_TL_MODE must be 'check' or 'read', got {MODE!r}"); sys.exit(2)
    if not os.path.exists(REGISTRY):
        print(f"[tl] missing {REGISTRY}"); sys.exit(1)
    reg = json.load(open(REGISTRY, encoding="utf-8"))
    spec = (reg.get("specifications") or {}).get(SPEC_ID)
    if not spec:
        print(f"[tl] {SPEC_ID} is not declared in {REGISTRY}"); sys.exit(1)
    fp = spec.get("inputs_fingerprint") or {}
    try:
        no_history = a1_tickers(spec)
    except ValueError as exc:
        print(f"[tl] REFUSING: {exc}"); sys.exit(1)

    # ── identity first: a substituted input must never cost a slot ────────
    receipts = {}
    for label, path in (("book", BOOK), ("panel", PANEL)):
        if not os.path.exists(path):
            print(f"[tl] missing {path} -- the declared {label} (book: committed at "
                  f"data/events/tax_loss_book.csv since 2026-11-28; first built by "
                  f"run 42977153884)")
            sys.exit(6)
        ok, why, receipts[label] = gu.verify_input(path, fp.get(label), strict=True)
        print(f"[tl] {why}")
        if not ok:
            print("[tl] REFUSING -- the inputs are not provably the declared ones.")
            sys.exit(5)
    print(f"[tl] amendment A1 covers {len(no_history)} ticker(s) from the registry"
          + (f": {', '.join(sorted(no_history))}" if no_history else ""))

    # ── the gate ──────────────────────────────────────────────────────────
    r = ref.Referee(registry_path=REGISTRY)
    print(r.status())
    # UTC, review N2: the registry's dates are UTC days; a local evening
    # read must not stamp a day earlier than the amendment it runs under.
    today = time.strftime("%Y-%m-%d", time.gmtime())
    v = r.authorize_read(SPEC_ID, today)
    if MODE == "check":
        print(f"\n[tl] CHECK ONLY. Inputs match. The Referee "
              f"{'WOULD' if v else 'would NOT'} authorise a read today: {v.reason}")
        print("[tl] No price fetched, no return computed, K untouched.")
        return
    if not v:
        print(f"\n[tl] REFEREE REFUSES: {v.reason}"); sys.exit(3)
    if not CONFIRM:
        print(f"\n[tl] Referee would allow this read ({v.reason}), but "
              f"QT_TL_CONFIRM_READ is not set. REFUSING: a read is permanent.")
        sys.exit(4)
    import subprocess
    try:
        # The registry too (review S3): an uncommitted edit to A1's list
        # would change the computation as surely as an edit to the code.
        porcelain = subprocess.run(["git", "status", "--porcelain", "--", *CODE_FILES, REGISTRY],
                                   capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        porcelain = f"git unavailable ({exc}); cannot prove the code is committed"
    why_not = code_refusal(dict(os.environ), porcelain)
    if why_not:
        print(f"\n[tl] REFUSING: {why_not}"); sys.exit(8)
    print(f"\n[tl] ⚠️ AUTHORISED READ -- {v.reason}. Anti-deferral applies from here.")

    cycles = cycles_from_book(read_book(BOOK))
    names = sorted({t for c in cycles.values() for t in c["names"]})
    closes, bench = fetch(names)
    gone = missing_prices(cycles, closes, no_history)
    if gone:
        print(f"\n[tl] REFUSING: {len(gone)} of {len(names) + 1} tickers have no price "
              f"after retries and are not covered by amendment A1 "
              f"({', '.join(gone[:20])}{' ...' if len(gone) > 20 else ''}).")
        print("[tl] The rehearsal priced every one, so this is a failed download. NO "
              "return was computed. Re-dispatch later.")
        sys.exit(7)
    listed = sorted(t for t in no_history if t in names)
    a1_missing = [t for t in listed if t not in closes]
    print(f"[tl] amendment A1: {len(listed)} listed ticker(s) in the book; "
          f"{len(a1_missing)} unpriced and charged as stopped at entry "
          f"({', '.join(a1_missing) or 'none'}).")
    res = measure(cycles, closes, bench, no_history)
    res["amendment_1"] = {
        "listed_in_book": listed,
        "applied_to": a1_missing,                    # the name spec §⑪ promises (review S2)
        "priced": [t for t in listed if t in closes],
        "charged_positions": [{"cycle": c["cycle"], "ticker": t}
                              for c in res["cycles"] for t in c.get("a1_charged", [])]}
    res["read_at"] = today
    res["provenance"] = provenance(receipts)
    os.makedirs(os.path.dirname(PRICES_OUT) or ".", exist_ok=True)
    snapshot_prices(cycles, closes, bench).to_csv(PRICES_OUT, index=False)
    res["provenance"]["price_snapshot_sha256"] = gu._canonical_sha256(PRICES_OUT)
    print("\n" + "=" * 74 + "\nTHE READ\n" + "=" * 74)
    for c in res["cleared"]:
        print(f"  CLEAR  {c}")
    for m in res["missed"]:
        print(f"  MISS   {m}")
    mm = res["mean_median_rule"]
    print(f"  {'CLEAR' if mm['holds'] else 'MISS '}  mean/median agree -- per name "
          f"{mm['per_name']['mean']:+.4f}/{mm['per_name']['median']:+.4f}, per cycle "
          f"{mm['per_cycle']['mean']:+.4f}/{mm['per_cycle']['median']:+.4f}")
    print(f"  positions: {res['positions']}")
    print(f"  criterion 8: {res['criterion_8_note']}")
    print(f"\n  VERDICT: {res['verdict']}")
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(_jsonable(res), f, indent=2)
    print(f"\n[tl] wrote {OUT}. Record it in {REGISTRY} (read_at {today}) in a "
          f"commit. This read cannot be repeated; no bug found afterwards reopens it.")


if __name__ == "__main__":
    main()
