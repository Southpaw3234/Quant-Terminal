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
Referee's authorisation (exit 3), and QT_TL_CONFIRM_READ=1 (exit 4). Inputs
are checked BEFORE the Referee so a substituted file can never cost a slot,
and nothing is fetched until all three have passed.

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


def live_returns(closes: pd.Series, entry: str, sessions: pd.DatetimeIndex):
    """Daily simple returns of one position over `sessions`, or None if the
    name has no close AT the entry session (it could not have been bought).

    ⚠️ DELIBERATE DIFFERENCE from run_value_backtest.py, which reindexes and
    takes pct_change, so a single missing row reads as NaN and -- under the
    two-tier rule -- is charged the delisting return. In a $50k ADV universe a
    day with no row is usually a day with no trade, not a death. Here an
    interior gap is forward-filled (a zero return); only sessions AFTER the
    name's last close are NaN, and only those can trigger a delisting charge.
    """
    s = closes.dropna()
    e = pd.Timestamp(entry)
    if e not in s.index:
        return None
    last = s.index.max()
    grid = pd.DatetimeIndex([e]).append(sessions)
    path = s.reindex(s.index.union(grid)).sort_index().ffill().reindex(grid)
    r = path.pct_change().iloc[1:]
    r[r.index > last] = np.nan
    return r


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


def measure_cycles(cycles: dict, closes: dict, bench: pd.Series,
                   delisting_return: float) -> dict:
    """Per-cycle daily series and holding-period numbers under one delisting
    assumption. Flat cycles are REPORTED with zero excess, never dropped."""
    out = {}
    for cyc in sorted(cycles):
        c = cycles[cyc]
        sessions = live_sessions(bench, c["entry"], c["exit"])
        rets, unpriced = {}, []
        for t in c["names"]:
            r = live_returns(closes[t], c["entry"], sessions) if t in closes else None
            if r is None:
                unpriced.append(t)
            else:
                rets[t] = r
        n = len(rets)
        b = bench.pct_change().reindex(sessions).fillna(0.0)
        rec = {"cycle": cyc, "entry": c["entry"], "exit": c["exit"],
               "n_named": len(c["names"]), "n_book": n,
               "unpriced_at_entry": sorted(unpriced),
               "n_sessions": int(len(sessions)), "flat": n < MIN_BOOK}
        if rec["flat"] or len(sessions) == 0:
            rec.update(flat=True, excess_daily=[], book_ret=0.0, bench_ret=0.0,
                       cycle_excess=0.0, per_name_excess=[], delisted=[])
            out[cyc] = rec
            continue
        frame = pd.DataFrame(rets, index=sessions)
        delisted = sorted(t for t in frame.columns if frame[t].isna().any())
        gross = ct.portfolio_daily_returns([(sessions[0], sorted(rets))], frame,
                                           delisting_return=delisting_return)
        net = ct.apply_costs(gross, {sessions[0]: 1.0}, COST_BPS)
        book_ret = float((1.0 + net).prod() - 1.0)
        bench_ret = float((1.0 + b).prod() - 1.0)
        # Per-name: buy at the entry close, hold to the exit close; a name
        # that stopped trading keeps its return to the last close and is then
        # charged the delisting return ONCE. Net of the same 50 bp, so the
        # per-name and per-cycle medians answer the same net question.
        # (Deliberate: the declaration names cost only in criterion 3; charging
        # it here too can only make criteria 6 and 7 harder to clear.)
        per_name = []
        for t in frame.columns:
            r = frame[t]
            hp = float((1.0 + r.fillna(0.0)).prod() - 1.0)
            if r.isna().any():
                hp = (1.0 + hp) * (1.0 + delisting_return) - 1.0
            per_name.append(hp - COST_BPS / 10_000.0 - bench_ret)
        rec.update(excess_daily=(net - b).tolist(), book_daily=net.tolist(),
                   bench_daily=b.tolist(), book_ret=book_ret, bench_ret=bench_ret,
                   cycle_excess=book_ret - bench_ret, per_name_excess=per_name,
                   delisted=delisted)
        out[cyc] = rec
    return out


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


def measure(cycles: dict, closes: dict, bench: pd.Series) -> dict:
    """Every criterion of §⑧. Returns the numbers AND the verdict.

    Each bar is reported as cleared or missed, so a near miss reads as a
    near miss. ALL NINE must clear; any single miss is NOT MET.
    """
    base = measure_cycles(cycles, closes, bench, DELISTING_BASE)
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
    min_book = min((r["n_book"] for r in counted), default=0)
    bar(bool(counted) and min_book >= MIN_BOOK,
        f"2 smallest counted book {min_book} vs >= {MIN_BOOK} "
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
        m = base if d == DELISTING_BASE else measure_cycles(cycles, closes, bench, d)
        e = [x for r in m.values() if not r["flat"] for x in r["excess_daily"]]
        if len(e) >= 2:
            pw, ps = _wrc_spa(e)
        else:
            pw = ps = float("nan")
        sens[str(d)] = {"wrc_p": pw, "spa_p": ps,
                        "clears": bool(pw < WRC_BAR and ps < WRC_BAR)}
    res["criterion_8"] = sens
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

    res["cleared"], res["missed"] = cleared, missed
    res["verdict"] = "MET" if not missed and len(cleared) == 9 else "NOT MET"
    return res


# ── the network, behind every gate ─────────────────────────────────────────

def fetch(tickers) -> tuple:
    """(closes_by_ticker, benchmark_closes). Lazy import; only `read` gets here."""
    import yfinance as yf
    need = sorted(set(tickers) | {BENCHMARK})
    out = {}
    for k in range(0, len(need), 100):
        chunk = need[k:k + 100]
        raw = yf.download(chunk, start=PRICE_START, end="2025-03-01", auto_adjust=True,
                          progress=False, threads=True, group_by="column")
        if raw is None or len(raw) == 0:
            continue
        close = raw["Close"] if isinstance(raw.columns, pd.MultiIndex) else raw[["Close"]]
        if isinstance(close, pd.Series):
            close = close.to_frame(chunk[0])
        for c in close.columns:
            s = pd.to_numeric(close[c], errors="coerce").dropna()
            if len(s):
                s.index = pd.DatetimeIndex(s.index).tz_localize(None).normalize()
                out[str(c)] = s
        print(f"  prices {min(k + 100, len(need))}/{len(need)}")
    return out, out.get(BENCHMARK)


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

    # ── identity first: a substituted input must never cost a slot ────────
    for label, path in (("book", BOOK), ("panel", PANEL)):
        if not os.path.exists(path):
            print(f"[tl] missing {path} -- fetch the declared {label} "
                  f"(book: artifact v27-spec4-tax-loss-book of run 42977153884)")
            sys.exit(6)
        ok, why, _ = gu.verify_input(path, fp.get(label), strict=True)
        print(f"[tl] {why}")
        if not ok:
            print("[tl] REFUSING -- the inputs are not provably the declared ones.")
            sys.exit(5)

    # ── the gate ──────────────────────────────────────────────────────────
    r = ref.Referee(registry_path=REGISTRY)
    print(r.status())
    today = time.strftime("%Y-%m-%d")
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
    print(f"\n[tl] ⚠️ AUTHORISED READ -- {v.reason}. Anti-deferral applies from here.")

    cycles = cycles_from_book(read_book(BOOK))
    names = sorted({t for c in cycles.values() for t in c["names"]})
    closes, bench = fetch(names)
    if bench is None or bench.empty:
        print(f"[tl] no {BENCHMARK} history -- the benchmark is declared and "
              f"cannot be substituted"); sys.exit(1)
    res = measure(cycles, closes, bench)
    res["read_at"] = today
    print("\n" + "=" * 74 + "\nTHE READ\n" + "=" * 74)
    for c in res["cleared"]:
        print(f"  CLEAR  {c}")
    for m in res["missed"]:
        print(f"  MISS   {m}")
    print(f"\n  VERDICT: {res['verdict']}")
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(_jsonable(res), f, indent=2)
    print(f"\n[tl] wrote {OUT}. Record it in {REGISTRY} (read_at {today}) in a "
          f"commit. This read cannot be repeated; no bug found afterwards reopens it.")


if __name__ == "__main__":
    main()
