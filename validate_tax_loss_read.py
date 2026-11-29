#!/usr/bin/env python3
"""Pure-logic validation for run_tax_loss_read.py. No network, no clock.

What this file exists to prevent, in order of cost:

  1. SPENDING SLOT 4 BY ACCIDENT. The read must refuse a substituted input
     (exit 5) before it asks the Referee, refuse without the Referee (exit 3),
     refuse without the explicit confirm switch (exit 4), and fetch nothing in
     `check` mode. Proved by running the script, not by reading it.
  2. MEASURING SOMETHING NOBODY DECLARED. Every constant is checked against
     the registry text of tax_loss_reversal_v1.
  3. THE QUIET WAYS A CALENDAR-TIME BOOK LIES: counting the entry day's own
     jump, counting days after the exit, scoring flat days against a live
     IWM, charging a delisting on a one-day data gap, charging it every day
     instead of once, dropping a flat cycle instead of reporting it, letting
     Newey-West pair one January with the next December, and calling
     criterion 8 met when one delisting assumption fails.

Synthetic prices only. A MET verdict is produced on purpose, from a
fabricated world, to prove the verdict can say MET at all; it says nothing
about the real book.
"""
from __future__ import annotations

import ast
import inspect
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import run_tax_loss_read as rx
import rehearse_tax_loss_availability as reh
from qt import calendar_time as ct
from qt import guards as gu

rx.WRC_B = 300      # speed only; the read uses the declared 2000

PASS, FAIL = [], []


def check(name: str, ok: bool, why: str = "") -> None:
    (PASS if ok else FAIL).append(name)
    print(f"  {'OK  ' if ok else 'FAIL'}  {name}" + (f"  — {why}" if why else ""))


# ── a synthetic market ──────────────────────────────────────────────────────

IDX = pd.bdate_range("2015-11-02", "2025-02-28")


def cycle_dates(year):
    e = IDX[IDX.searchsorted(pd.Timestamp(f"{year}-12-15"))]
    x = IDX[IDX.searchsorted(pd.Timestamp(f"{year + 1}-01-31"))]
    return str(e.date()), str(x.date())


def series(daily: float, start=100.0) -> pd.Series:
    return pd.Series(start * (1.0 + daily) ** np.arange(len(IDX)), index=IDX)


def world(book_daily=0.0, bench_daily=0.0, names=6, years=range(2015, 2025)):
    cycles, closes = {}, {}
    for y in years:
        e, x = cycle_dates(y)
        nm = [f"S{y}{i}" for i in range(names)]
        cycles[y] = {"entry": e, "exit": x, "names": nm}
        for t in nm:
            closes[t] = series(book_daily)
    return cycles, closes, series(bench_daily)


# ── 1. the arithmetic ───────────────────────────────────────────────────────

def test_hand_computed():
    print("\none cycle, hand-computed")
    cyc, cl, b = world(book_daily=0.001, years=[2016])
    m = rx.measure_cycles(cyc, cl, b, rx.DELISTING_BASE)[2016]
    n = len(rx.live_sessions(b, cyc[2016]["entry"], cyc[2016]["exit"]))
    want = 1.001 ** n - 1 - 0.005
    check("book-return-hand-computed", abs(m["book_ret"] - want) < 1e-12,
          f"{m['book_ret']:.10f} vs {want:.10f}: +0.1%/day held for {n} sessions, "
          f"less 50 bp of starting capital, once")
    check("cost-charged-once-per-cycle",
          abs(m["book_daily"][0] - (1.001 - 0.005 - 1)) < 1e-12
          and abs((1 + pd.Series(m["book_daily"])).prod() - 1 - want) < 1e-12,
          "one round trip a year, taken at entry; the daily path compounds to the cycle return")
    check("sessions-are-entry-exclusive-exit-inclusive",
          m["n_sessions"] == n and rx.live_sessions(b, cyc[2016]["entry"], cyc[2016]["exit"])[0]
          > pd.Timestamp(cyc[2016]["entry"]),
          "bought AT the entry close, so the first return is the next session")


def test_look_ahead_and_flat_days():
    print("\nnothing outside the holding window can reach the number")
    cyc, cl, b = world(years=[2018])
    e, x = pd.Timestamp(cyc[2018]["entry"]), pd.Timestamp(cyc[2018]["exit"])
    jumpy = series(0.0)
    jumpy[jumpy.index >= e] *= 1.5            # +50% ON the entry day itself
    jumpy[jumpy.index > x] *= 3.0              # +200% the day after exit
    cl[cyc[2018]["names"][0]] = jumpy
    m = rx.measure_cycles(cyc, cl, b, rx.DELISTING_BASE)[2018]
    check("entry-day-jump-not-counted-and-post-exit-invisible",
          abs(m["book_ret"] - (-0.005)) < 1e-12,
          f"book {m['book_ret']:+.6f}: a +50% entry-day move and a tripling after "
          f"exit would both show here if the window leaked")
    cyc2, cl2, b2 = world(years=[2016, 2017])
    r = rx.measure(cyc2, cl2, b2)
    live = sum(len(rx.live_sessions(b2, c["entry"], c["exit"])) for c in cyc2.values())
    check("flat-days-excluded-from-the-series", r["n_sessions"] == live and live < 80,
          f"{r['n_sessions']} measured sessions = live sessions only; scoring the "
          f"~480 flat days against IWM would measure IWM, not the hypothesis")


def test_delisting():
    print("\na data gap is not a death; a death is charged once")
    cyc, cl, b = world(book_daily=0.0, years=[2019])
    t_gap, t_dead = cyc[2019]["names"][0], cyc[2019]["names"][1]
    s = rx.live_sessions(b, cyc[2019]["entry"], cyc[2019]["exit"])
    gap = series(0.002)
    cl[t_gap] = gap.drop(s[5])                    # one interior row missing
    dead = series(0.0)
    cl[t_dead] = dead[dead.index <= s[9]]          # stops trading after s[9]
    m = rx.measure_cycles(cyc, cl, b, -0.30)[2019]
    check("interior-gap-is-not-a-delisting", t_gap not in m["delisted"] and t_dead in m["delisted"],
          f"delisted={m['delisted']}: a $50k-ADV name with no row for a day did not die")
    pn = dict(zip(sorted(cyc[2019]["names"]), m["per_name_excess"]))
    want_gap = (1.002) ** len(s) - 1 - 0.005
    check("interior-gap-keeps-its-full-return", abs(pn[t_gap] - want_gap) < 1e-12,
          f"{pn[t_gap]:.8f} vs {want_gap:.8f}: the two-day move lands on the next row")
    check("death-charged-once-per-name", abs(pn[t_dead] - (-0.30 - 0.005)) < 1e-12,
          f"{pn[t_dead]:+.6f}: flat until it stopped, then -30% ONCE (charged daily "
          f"it would compound toward -100%)")
    alive = dict(cl)
    alive[t_dead] = series(0.0)
    m_alive = rx.measure_cycles(cyc, alive, b, -0.30)[2019]
    n = len(cyc[2019]["names"])
    diff = m["book_ret"] - m_alive["book_ret"]
    check("death-charged-once-in-the-book", abs(diff - (-0.30 / n)) < 1e-12,
          f"book difference {diff:+.6f} vs {-0.30 / n:+.6f}: the dead sleeve loses 30% "
          f"once and is frozen, not charged again each remaining day")
    m100 = rx.measure_cycles(cyc, cl, b, -1.0)[2019]
    pn100 = dict(zip(sorted(cyc[2019]["names"]), m100["per_name_excess"]))
    check("sensitivity-reaches-total-loss", abs(pn100[t_dead] - (-1.0 - 0.005)) < 1e-12)


def test_flat_and_unpriced():
    print("\na thin cycle is reported, not dropped")
    cyc, cl, b = world(book_daily=0.003, years=range(2015, 2025))
    cyc[2020]["names"] = cyc[2020]["names"][:4]                 # below MIN_BOOK
    cl[cyc[2021]["names"][0]] = series(0.003)[IDX > pd.Timestamp(cyc[2021]["entry"])]
    r = rx.measure(cyc, cl, b)
    c20 = [c for c in r["cycles"] if c["cycle"] == 2020][0]
    c21 = [c for c in r["cycles"] if c["cycle"] == 2021][0]
    check("flat-cycle-reported-not-dropped",
          r["flat_cycles"] == [2020] and c20["cycle_excess"] == 0.0 and r["n_cycles"] == 10,
          "dropping it would turn 9-of-9 into a cleaner record than 9-of-10")
    check("flat-cycle-counts-against-criterion-5", r["positive_cycles"] == 9)
    check("unpriced-at-entry-excluded-and-named",
          c21["unpriced_at_entry"] == [cyc[2021]["names"][0]] and c21["n_book"] == 5,
          "a name with no entry close could not have been bought; it is named, not hidden")


def test_newey_west_within():
    print("\nNewey-West does not reach across the ten-month gap")
    rng = np.random.default_rng(3)
    one = rng.normal(0.001, 0.01, 300)
    check("single-group-equals-house-t", abs(rx.nw_t_within([one]) - ct.t_stat(one, 10)) < 1e-9)
    g = [np.full(30, 0.01) + rng.normal(0, 1e-3, 30), np.full(30, -0.01) + rng.normal(0, 1e-3, 30)]
    within, pooled = rx.nw_t_within(g), ct.t_stat(np.concatenate(g), 10)
    check("cross-cycle-pairs-excluded", abs(within - pooled) > 1e-6,
          f"within {within:.4f} vs concatenated {pooled:.4f}: concatenation pairs the "
          f"last day of one cycle with the first of the next")


def test_verdicts():
    print("\nthe verdict can say MET, says NOT MET on nothing, and needs all three for 8")
    # 150 names: the declared phantom rule charges max(3, ceil(2%)) total losses
    # per cycle, so a 6-name toy book loses half its value to phantoms by
    # design. Real books hold 173-311 names.
    cyc, cl, b = world(book_daily=0.004, bench_daily=0.0, names=150)
    for y in cyc:  # some noise so the bootstrap has a distribution
        rng = np.random.default_rng(y)
        for t in cyc[y]["names"]:
            cl[t] = pd.Series(100 * np.cumprod(1 + 0.004 + rng.normal(0, 0.002, len(IDX))), index=IDX)
    good = rx.measure(cyc, cl, b)
    check("fabricated-strong-world-is-MET", good["verdict"] == "MET" and len(good["cleared"]) == 9,
          f"missed={good['missed']}")
    cyc0, cl0, b0 = world(book_daily=0.0, bench_daily=0.0)
    for y in cyc0:
        rng = np.random.default_rng(100 + y)
        for t in cyc0[y]["names"]:
            cl0[t] = pd.Series(100 * np.cumprod(1 + rng.normal(0, 0.01, len(IDX))), index=IDX)
    null = rx.measure(cyc0, cl0, b0)
    check("noise-world-is-NOT-MET", null["verdict"] == "NOT MET")

    calls = {"n": 0}
    real = rx._wrc_spa

    def third_fails(x):
        calls["n"] += 1
        return (0.5, 0.5) if calls["n"] == 3 else (0.001, 0.001)
    rx._wrc_spa = third_fails
    try:
        r = rx.measure(cyc, cl, b)
    finally:
        rx._wrc_spa = real
    check("criterion-8-needs-every-delisting-assumption",
          r["verdict"] == "NOT MET" and any(m.startswith("8 ") for m in r["missed"]),
          "§⑧: the verdict must be unchanged across -30%, 0% and -100%")
    p9 = good["criterion_9"]
    want = sum(reh.phantom_count(c["n_book"]) for c in good["cycles"] if not c["flat"])
    check("criterion-9-uses-the-declared-phantom-rule", p9["phantoms_total"] == want == 30,
          f"{p9['phantoms_total']} phantoms: ceil(2% x 150) = 3 per cycle")


# ── 1b. the integrity review's findings, 2026-11-28 ─────────────────────────

def test_buy_and_hold():
    print("\nthe book is bought once and held (review B1)")
    cyc, cl, b = world(years=[2017], names=8)
    rng = np.random.default_rng(7)
    for t in cyc[2017]["names"]:
        cl[t] = pd.Series(100 * np.cumprod(1 + rng.normal(0.001, 0.03, len(IDX))), index=IDX)
    m = rx.measure_cycles(cyc, cl, b, rx.DELISTING_BASE)[2017]
    want = float(np.mean(m["per_name_gross"])) - 0.005
    check("book-is-mean-of-held-names-minus-cost", abs(m["book_ret"] - want) < 1e-12,
          f"{m['book_ret']:.10f} vs {want:.10f} on names with DIFFERENT paths; a daily "
          f"rebalance would differ here (every earlier fixture had identical paths)")
    check("per-name-excess-averages-to-cycle-excess",
          abs(np.mean(m["per_name_excess"]) - m["cycle_excess"]) < 1e-12)

    cyc, cl, b = world(years=range(2015, 2025), names=200)
    rng = np.random.default_rng(1)
    for y in cyc:
        for t in cyc[y]["names"]:
            side = rng.integers(0, 2, len(IDX))
            cl[t] = pd.Series(100 * (1 + 0.02 * (2 * side - 1)), index=IDX)
    r = rx.measure(cyc, cl, b)
    gone = {m[:2].strip() for m in r["missed"]}
    check("bid-ask-bounce-world-is-NOT-MET",
          r["verdict"] == "NOT MET" and {"3", "5", "7"} <= gone and r["ann_excess"] < 0,
          f"no effect, closes at random on a 4% spread: ann excess {r['ann_excess']:+.4f}, "
          f"{r['positive_cycles']}/10 positive. Daily rebalancing turned this into "
          f"+6.8%, t 4.57, 10/10 and cleared seven criteria")


def test_criterion_2_can_fail():
    print("\ncriterion 2 counts names still trading (review S1)")
    cyc, cl, b = world(book_daily=0.004, years=range(2015, 2025), names=6)
    s = rx.live_sessions(b, cyc[2022]["entry"], cyc[2022]["exit"])
    for t in cyc[2022]["names"][:2]:
        cl[t] = series(0.004)[IDX <= s[3]]
    r = rx.measure(cyc, cl, b)
    check("two-deaths-leave-four-trading-and-criterion-2-misses",
          r["min_trading_names"] == 4 and any(m.startswith("2 ") for m in r["missed"]),
          "a 6-name book losing two names trades on with 4, below the declared 5. "
          "The first version could not fail this criterion at all")
    cyc2, cl2, b2 = world(book_daily=0.004, years=range(2015, 2025), names=6)
    r2 = rx.measure(cyc2, cl2, b2)
    check("criterion-2-clears-when-every-session-has-5", r2["min_trading_names"] == 6
          and not any(m.startswith("2 ") for m in r2["missed"]))


def test_stale_exit():
    print("\na halt across the exit is not a sale at a stale price (review S2)")
    cyc, cl, b = world(years=[2020], names=6)
    s = rx.live_sessions(b, cyc[2020]["entry"], cyc[2020]["exit"])
    names = sorted(cyc[2020]["names"])
    halted, thin, reused = names[0], names[1], names[2]
    x = series(0.0)
    cl[halted] = x[(x.index <= s[-8]) | (x.index > s[-1] + pd.Timedelta(days=10))]
    cl[thin] = x[(x.index <= s[-4]) | (x.index > s[-1])]
    cl[reused] = x[(x.index <= s[4]) | (x.index > s[-1] + pd.Timedelta(days=60))]
    m = rx.measure_cycles(cyc, cl, b, -0.30)[2020]
    check("halt-spanning-the-exit-is-a-stop",
          halted in m["delisted"],
          "no print in the last 7 sessions up to the exit: it could not be sold there, "
          "even though it trades again in February")
    check("ticker-reused-after-death-still-dead", reused in m["delisted"],
          "the last close is taken within the holding window, not over the whole series")
    check("short-gap-before-exit-flagged-not-charged",
          thin not in m["delisted"] and thin in m["stale_exit"],
          "3 quiet sessions before the exit are a thin name, not a death; the exit "
          "price is not an actual print, and the read counts how often that happens")


def test_mean_median_rule():
    print("\nthe declared mean/median rule (review B2)")
    check("rule-agree", rx.mean_median_agree([0.1, 0.2, -0.05]) is True)
    check("rule-lottery-tickets-disagree", rx.mean_median_agree([-0.04] * 6 + [0.5] * 4) is False,
          "spec #2's shape: the median name lost, a few large winners made the mean positive")
    check("rule-empty-is-not-vacuous", rx.mean_median_agree([]) is False)
    cyc, cl, b = world(years=range(2015, 2025), names=10)
    for y in cyc:
        for i, t in enumerate(sorted(cyc[y]["names"])):
            cl[t] = series(-0.0004 if i < 6 else 0.004)
    r = rx.measure(cyc, cl, b)
    check("lottery-book-fails-the-rule", r["mean_median_rule"]["per_name"]["agree"] is False
          and r["verdict"] == "NOT MET",
          f"per name mean {r['mean_median_rule']['per_name']['mean']:+.4f}, median "
          f"{r['mean_median_rule']['per_name']['median']:+.4f}")
    cyc, cl, b = world(book_daily=0.004, names=150)
    for y in cyc:
        rng = np.random.default_rng(y)
        for t in cyc[y]["names"]:
            cl[t] = pd.Series(100 * np.cumprod(1 + 0.004 + rng.normal(0, 0.002, len(IDX))), index=IDX)
    real = rx.mean_median_agree
    rx.mean_median_agree = lambda v: False
    try:
        forced = rx.measure(cyc, cl, b)
    finally:
        rx.mean_median_agree = real
    check("verdict-requires-the-rule",
          len(forced["cleared"]) == 9 and forced["verdict"] == "NOT MET",
          "all nine bars clear on the strong world, the rule is forced to fail, and "
          "the verdict must be NOT MET (behavioural, not a reading of the source)")


def test_fetch_coverage_and_code():
    print("\na failed download or uncommitted code refuses the read (review B3, S4)")
    cyc, cl, b = world(years=[2016, 2017], names=6)
    full = dict(cl, IWM=b)
    check("complete-prices-pass", rx.missing_prices(cyc, full) == [])
    part = {k: v for k, v in full.items() if k not in ("S20163", "IWM")}
    part["S20171"] = pd.Series([np.nan, np.nan], index=IDX[:2])
    check("missing-and-empty-and-benchmark-refused",
          rx.missing_prices(cyc, part) == ["IWM", "S20163", "S20171"],
          "a rate-limited chunk or an all-NaN column must stop the read, not shrink the book")
    check("actions-off-master-refused",
          rx.code_refusal({"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/v27/x"}, "") is not None)
    check("actions-master-clean-allowed",
          rx.code_refusal({"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/master"}, "") is None)
    check("uncommitted-code-refused", rx.code_refusal({}, " M run_tax_loss_read.py\n") is not None)
    snap = rx.snapshot_prices(cyc, cl, b)
    lo = min(pd.Timestamp(c["entry"]) for c in cyc.values())
    hi = max(pd.Timestamp(c["exit"]) for c in cyc.values())
    d = pd.to_datetime(snap["date"])
    check("price-snapshot-covers-the-windows-only",
          len(snap) > 0 and d.min() >= lo and d.max() <= hi and "IWM" in set(snap["ticker"]))


# ── 2. the declaration ──────────────────────────────────────────────────────

def test_constants_match_registry():
    print("\nevery constant is the declared one")
    reg = json.load(open("data/registry/specifications.json", encoding="utf-8"))
    p = reg["specifications"]["tax_loss_reversal_v1"]["params"]
    crit = " | ".join(p["criteria"])
    check("cost", p["round_trip_cost_bps"] == rx.COST_BPS == 50.0)
    check("delisting-base-and-sensitivities",
          "-30% base" in p["delisting_assumption"] and "0%" in p["delisting_assumption"]
          and "-100%" in p["delisting_assumption"]
          and rx.DELISTING_BASE == -0.30 and set(rx.DELISTING_SENSITIVITIES) == {-0.30, 0.0, -1.0})
    check("reality-check-bar", "0.0167" in p["reality_check"] and rx.WRC_BAR == 0.0167)
    check("newey-west-lag-within-cycle", "lag 10, within cycle" in p["standard_error"] and rx.NW_LAG == 10)
    check("criteria-bars",
          ">= 250" in crit and rx.MIN_SESSIONS == 250
          and ">= 5 names" in crit and rx.MIN_BOOK == 5
          and ">= 7 of 10" in crit and rx.MIN_POSITIVE_CYCLES == 7 and rx.N_CYCLES == 10
          and ">= 2.0" in crit and rx.MIN_T == 2.0)
    check("benchmark", rx.BENCHMARK in p["benchmark"])
    check("phantom-rule-shared-with-the-rehearsal",
          reh.PHANTOM_FRACTION == 0.02 and reh.PHANTOM_FLOOR == 3 and reh.PHANTOM_RETURN == -1.0
          and "2% of that cycle's book" in p["survivorship_bound"],
          "the read imports the rehearsal's phantom functions rather than restating them")


def test_amendment_a1():
    print("\namendment A1: listed tickers with no history are held and charged, 2026-11-29")
    cyc, cl, b = world(book_daily=0.0, years=[2019])
    names = sorted(cyc[2019]["names"])
    gone, priced = names[0], names[1]
    s = rx.live_sessions(b, cyc[2019]["entry"], cyc[2019]["exit"])
    del cl[gone]
    cl[priced] = series(0.003)
    listed = frozenset({gone, priced})

    vals = {}
    for d in (-0.30, 0.0, -1.0):
        m = rx.measure_cycles(cyc, cl, b, d, listed)[2019]
        vals[d] = dict(zip(sorted(n for n in names), m["per_name_gross"]))[gone]
    check("a1-charged-at-the-declared-delisting-return",
          abs(vals[-0.30] + 0.30) < 1e-12 and abs(vals[0.0]) < 1e-12 and abs(vals[-1.0] + 1.0) < 1e-12,
          f"gross {vals[-0.30]:+.4f} / {vals[0.0]:+.4f} / {vals[-1.0]:+.4f} under -30% / 0% / -100%: "
          f"the sleeve is 0.70 / 1.00 / 0.00 from the first live session")
    m = rx.measure_cycles(cyc, cl, b, -0.30, listed)[2019]
    check("a1-counts-in-the-book-not-as-trading",
          m["n_book"] == 6 and m["unpriced_at_entry"] == [] and m["a1_charged"] == [gone]
          and m["min_trading_names"] == 5 and gone in m["delisted"],
          f"n_book {m['n_book']}, trading {m['min_trading_names']}, charged {m['a1_charged']}")
    want = 1.003 ** len(s) - 1
    got = dict(zip(names, m["per_name_gross"]))[priced]
    check("a1-listed-ticker-that-prices-uses-its-prices",
          abs(got - want) < 1e-12 and priced not in m["a1_charged"],
          f"{got:.8f} vs {want:.8f}: the list exempts a refusal, it does not override a price")
    m0 = rx.measure_cycles(cyc, cl, b, -0.30)[2019]
    check("a1-inverted-without-the-list-the-name-is-dropped",
          m0["unpriced_at_entry"] == [gone] and m0["n_book"] == 5 and m0["a1_charged"] == [],
          "proves the list is what changes the treatment: the old path drops it (survivor bias)")

    full = dict(cl, IWM=b)
    check("a1-unlisted-missing-still-refuses",
          rx.missing_prices(cyc, full) == [gone] and rx.missing_prices(cyc, full, listed) == [],
          "exit 7 stays for every ticker A1 does not name")
    nob = {k: v for k, v in full.items() if k != "IWM"}
    check("a1-never-excuses-the-benchmark",
          rx.missing_prices(cyc, nob, frozenset({"IWM", gone})) == ["IWM"])

    cyc10, cl10, b10 = world(book_daily=0.001, years=range(2015, 2025), names=8)
    g10 = sorted(cyc10[2022]["names"])[0]
    del cl10[g10]
    r = rx.measure(cyc10, cl10, b10, frozenset({g10}))
    check("a1-reaches-every-criterion-8-sensitivity",
          all(v["n_a1_charged_at_entry"] == 1 for v in r["criterion_8"].values())
          and r["positions"]["a1_charged_at_entry"] == 1 and "amendment A1" in r["criterion_8_note"],
          f"{ {k: v['n_a1_charged_at_entry'] for k, v in r['criterion_8'].items()} }")

    reg = json.load(open("data/registry/specifications.json", encoding="utf-8"))
    spec = reg["specifications"]["tax_loss_reversal_v1"]
    lst = rx.a1_tickers(spec)
    check("a1-list-read-from-the-registry",
          lst == frozenset({"ACHV", "CHAI", "DDC", "EVFM", "EZRA", "ITGR", "KPTI",
                            "RAASY", "SNTI", "SOS", "SSTI", "TBIO"}), f"{sorted(lst)}")
    check("a1-absent-means-empty", rx.a1_tickers({}) == frozenset())
    try:
        rx.a1_tickers({"amendments": [{"id": "A1", "no_history_tickers": "ACHV"}]})
        bad = False
    except ValueError:
        bad = True
    check("a1-malformed-fails-closed", bad, "a string where a list belongs refuses the read")
    lits = {n.value for n in ast.walk(ast.parse(inspect.getsource(rx)))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    check("a1-no-ticker-literal-in-the-script", not (lits & set(lst)),
          "the list lives in the dated registry entry; editable code cannot widen it")
    a = [x for x in spec.get("amendments", []) if x.get("id") == "A1"][0]
    rec = spec["inputs_fingerprint"]["recorded_at"]
    check("a1-recorded-after-inputs-and-before-any-read",
          rec <= a["recorded_at"] and (not spec.get("read_at") or a["recorded_at"] <= spec["read_at"])
          and a.get("chosen_without_prices") is True,
          f"inputs {rec} <= A1 {a['recorded_at']} <= read {spec.get('read_at') or 'unread'}")
    main = [f for f in ast.walk(ast.parse(inspect.getsource(rx)))
            if isinstance(f, ast.FunctionDef) and f.name == "main"][0]
    # Review N3: the argument must BE the registry list, not any 4th/3rd arg.
    calls = {n.func.id: (len(n.args), isinstance(n.args[-1], ast.Name) and n.args[-1].id)
             for n in ast.walk(main)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id in ("measure", "missing_prices")}
    check("a1-main-hands-the-list-to-both",
          calls == {"measure": (4, "no_history"), "missing_prices": (3, "no_history")}, f"{calls}")

    print("\namendment A1, after the integrity review (S1-S3, N2-N4)")
    # N3: per session, not the minimum -- stopped_after=0 would pass a min check.
    cyc, cl, b = world(book_daily=0.0, years=[2019])
    g = sorted(cyc[2019]["names"])[0]
    del cl[g]
    m = rx.measure_cycles(cyc, cl, b, -0.30, frozenset({g}))[2019]
    n = len(cyc[2019]["names"])
    check("a1-loss-lands-on-the-first-live-session",
          abs(m["book_daily"][0] - ((1 - 0.30 / n - 0.005) - 1)) < 1e-12
          and all(abs(x) < 1e-12 for x in m["book_daily"][1:]),
          f"day 1 {m['book_daily'][0]:+.6f}: the -30%/n drop and the 50 bp on the first "
          f"session, nothing after -- the name never trades in the window")
    pos = rx._a1_position(rx.live_sessions(b, cyc[2019]["entry"], cyc[2019]["exit"]))
    check("a1-position-never-trading", pos["stopped_after"] == -1 and not pos["exit_is_print"])
    # S1 and S2: the positions block must not claim coverage A1 papered over.
    cyc10, cl10, b10 = world(book_daily=0.001, years=range(2015, 2025), names=8)
    g10 = sorted(cyc10[2022]["names"])[0]
    del cl10[g10]
    r = rx.measure(cyc10, cl10, b10, frozenset({g10}))
    p = r["positions"]
    check("a1-not-counted-as-priced",
          p["in_book"] == 80 and p["priced_at_entry"] == 79 and p["a1_charged_at_entry"] == 1,
          f"{p}: 80 held, 79 priced -- not 80 of 80")
    check("a1-not-counted-as-stopping-in-window",
          p["stopped_trading_in_window"] == 0
          and all(v["n_stopped_positions"] == 0 and v["n_a1_charged_at_entry"] == 1
                  for v in r["criterion_8"].values())
          and "UNINFORMATIVE" not in r["criterion_8_note"],
          "the rehearsal's '0 stopped in window' stays comparable; A1 is named apart, and "
          "the sensitivity is informative because A1's names differ across the three")
    # N4: a second A1 widens nothing.
    try:
        rx.a1_tickers({"amendments": [{"id": "A1", "no_history_tickers": ["X"]},
                                      {"id": "A1", "no_history_tickers": ["Y"]}]})
        dup = False
    except ValueError:
        dup = True
    check("a1-duplicate-entry-refused", dup, "two entries claiming A1 refuse the read")
    src = inspect.getsource(rx.main)
    tree = ast.parse(inspect.getsource(rx))
    porcelain = [n for n in ast.walk(tree) if isinstance(n, ast.List)
                 and any(isinstance(e, ast.Constant) and e.value == "--porcelain" for e in n.elts)]
    check("a1-registry-in-the-committed-code-check",
          len(porcelain) == 1 and any(isinstance(e, ast.Name) and e.id == "REGISTRY"
                                      for e in porcelain[0].elts),
          "an uncommitted edit to A1's list must refuse the read like an edit to the code (S3)")
    prov = inspect.getsource(rx.provenance)
    check("a1-provenance-records-the-registry", '"registry_sha256"' in prov
          and "_canonical_sha256(REGISTRY)" in prov)
    check("read-date-is-utc", 'time.gmtime()' in src and 'time.strftime("%Y-%m-%d")' not in src,
          "N2: a local evening read must not stamp a day before the amendment")


# ── 3. structure: what the code COULD do ────────────────────────────────────

def _imports_at_module_level(mod) -> set:
    out = set()
    for n in ast.parse(inspect.getsource(mod)).body:
        if isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            out.add(n.module)
    return out


def test_structure():
    print("\nthe network sits behind every gate")
    top = _imports_at_module_level(rx)
    for m in ("yfinance", "requests"):
        check(f"no-module-level-{m}", m not in top,
              "check mode and this suite must be unable to reach a price")
    fetchers = [f.name for f in ast.walk(ast.parse(inspect.getsource(rx)))
                if isinstance(f, ast.FunctionDef)
                and any(isinstance(n, ast.Import) and any(a.name == "yfinance" for a in n.names)
                        for n in ast.walk(f))]
    check("only-fetch-imports-yfinance", fetchers == ["fetch"], f"{fetchers}")
    check("measure-takes-prices-as-arguments",
          list(inspect.signature(rx.measure).parameters) == ["cycles", "closes", "bench", "no_history"],
          "the arithmetic is handed prices (and A1's list); it cannot fetch its own")
    main = [f for f in ast.walk(ast.parse(inspect.getsource(rx)))
            if isinstance(f, ast.FunctionDef) and f.name == "main"][0]

    def first_line(pred):
        ls = [n.lineno for n in ast.walk(main) if pred(n)]
        return min(ls) if ls else 10 ** 9
    call = lambda name: (lambda n: isinstance(n, ast.Call) and (
        (isinstance(n.func, ast.Attribute) and n.func.attr == name)
        or (isinstance(n.func, ast.Name) and n.func.id == name)))
    l_verify, l_ref, l_auth = first_line(call("verify_input")), first_line(call("Referee")), first_line(call("authorize_read"))
    l_confirm = first_line(lambda n: isinstance(n, ast.Name) and n.id == "CONFIRM")
    l_fetch, l_measure = first_line(call("fetch")), first_line(call("measure"))
    check("order-identity-referee-confirm-then-fetch",
          l_verify < l_ref < l_auth < l_confirm < l_fetch < l_measure,
          f"lines {l_verify} < {l_ref} < {l_auth} < {l_confirm} < {l_fetch} < {l_measure}: "
          f"a substituted input must never cost a slot, and nothing is fetched before both switches")
    check("does-not-write-the-registry",
          "record_read" not in {n.attr for n in ast.walk(main) if isinstance(n, ast.Attribute)}
          and "save" not in {n.attr for n in ast.walk(main) if isinstance(n, ast.Attribute)},
          "recording the read is the operator's commit, as for every earlier read")


def test_ticker_na():
    print("\nticker NA survives")
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "b.csv")
        open(p, "w", encoding="utf-8").write(
            "cycle,entry_ts,exit_ts,ticker,ytd_return,base_ts\n"
            "2016,2016-12-15,2017-01-31,NA,-0.5,2015-12-31\n")
        rows = rx.read_book(p)
    check("ticker-NA-survives", [r["ticker"] for r in rows] == ["NA"],
          "pandas turns Nano Labs into NaN; the book must not lose a position that way")


# ── 4. the switches, by running the script ──────────────────────────────────

def _run(env_extra: dict) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("QT_TL_CONFIRM_READ", None)
    env.update(env_extra)
    return subprocess.run([sys.executable, "run_tax_loss_read.py"], env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=120)


def test_switches():
    print("\nthe switches, exercised (no network: every path exits before fetch)")
    with tempfile.TemporaryDirectory() as d:
        book, panel = os.path.join(d, "book.csv"), os.path.join(d, "panel.csv")
        open(book, "w", encoding="utf-8").write(
            "cycle,entry_ts,exit_ts,ticker,ytd_return,base_ts\n2016,2016-12-15,2017-01-31,AAA,-0.4,2015-12-31\n")
        open(panel, "w", encoding="utf-8").write("date,ticker,adv\n2016-11-30,AAA,100000\n")

        def registry(read_at=""):
            p = os.path.join(d, f"reg{read_at or 'unread'}.json")
            json.dump({"k_budget": 5, "terminal_date": "2099-12-31", "specifications": {
                "tax_loss_reversal_v1": {"spec_id": "tax_loss_reversal_v1", "declared_at": "2026-11-28",
                                         "read_at": read_at, "params": {},
                                         "inputs_fingerprint": {"book": gu.input_receipt(book),
                                                                "panel": gu.input_receipt(panel)},
                                         "result": {}}}}, open(p, "w", encoding="utf-8"))
            return p
        base = {"QT_TL_BOOK": book, "QT_TL_PANEL": panel, "QT_TL_OUT": os.path.join(d, "out.json")}
        r = _run(dict(base, QT_TL_REGISTRY=registry(), QT_TL_MODE="check"))
        check("check-mode-exits-clean-and-fetches-nothing",
              r.returncode == 0 and "CHECK ONLY" in r.stdout and "prices" not in r.stdout
              and not os.path.exists(base["QT_TL_OUT"]), f"rc={r.returncode} {r.stdout[-200:]}{r.stderr[-300:]}")
        r = _run(dict(base, QT_TL_REGISTRY=registry(), QT_TL_MODE="read"))
        check("read-without-confirm-is-refused", r.returncode == 4, f"rc={r.returncode}")
        r = _run(dict(base, QT_TL_REGISTRY=registry("2026-12-01"), QT_TL_MODE="read",
                      QT_TL_CONFIRM_READ="1"))
        check("read-already-spent-is-refused-by-the-referee", r.returncode == 3,
              f"rc={r.returncode}: anti-deferral")
        reg_ok = registry()
        open(book, "a", encoding="utf-8").write("2016,2016-12-15,2017-01-31,BBB,-0.6,2015-12-31\n")
        r = _run(dict(base, QT_TL_REGISTRY=reg_ok, QT_TL_MODE="read", QT_TL_CONFIRM_READ="1"))
        check("substituted-input-refused-before-the-referee", r.returncode == 5
              and "K " not in r.stdout, f"rc={r.returncode}: checked before the Referee is even consulted")
        r = _run(dict(base, QT_TL_REGISTRY=reg_ok, QT_TL_MODE="check",
                      QT_TL_BOOK=os.path.join(d, "nope.csv")))
        check("missing-input-has-its-own-exit-and-names-the-fix",
              r.returncode == 6 and "42977153884" in r.stdout, f"rc={r.returncode}")
        check("no-result-written-on-any-refusal", not os.path.exists(base["QT_TL_OUT"]))


def main():
    print("=" * 70)
    print("tax_loss_reversal_v1 read — synthetic prices, no network")
    print("=" * 70)
    test_hand_computed()
    test_look_ahead_and_flat_days()
    test_delisting()
    test_flat_and_unpriced()
    test_newey_west_within()
    test_verdicts()
    test_buy_and_hold()
    test_criterion_2_can_fail()
    test_stale_exit()
    test_mean_median_rule()
    test_fetch_coverage_and_code()
    test_constants_match_registry()
    test_amendment_a1()
    test_structure()
    test_ticker_na()
    test_switches()
    print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
    if FAIL:
        for f in FAIL:
            print(f"  FAILED  {f}")
        sys.exit(1)
    print("All checks passed. No network touched, no real return computed, K untouched.")


if __name__ == "__main__":
    main()
