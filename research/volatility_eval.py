#!/usr/bin/env python3
"""Out-of-sample test of the volatility policy that qt/volatility.py ships.

Run 1 (2026-11-26, seed 20261126) compared EWMA, a 63-day rolling variance,
GARCH and GJR-GARCH on 90 stocks and chose the policy's thresholds from what
it found. This file tests that policy on a FRESH sample -- different seed,
the run-1 tickers excluded -- so the thresholds are checked rather than
reused on the data that suggested them.

Policies, each forecasting every session 2021-01-04 .. 2025-08-29 with
parameters estimated only on earlier data (GJR refit every 21 sessions):

  A  EWMA-N     EWMA variance, normal quantile               (the baseline)
  B  EWMA-FHS   EWMA variance, filtered-historical quantile
  C  GJR-t      GJR-GARCH, its own Student-t quantile, NO gates, NO floor
  P  POLICY     what ships: guarded + floored GJR with an FHS quantile where
                the stock is eligible, B everywhere else

Scores: 1-day QLIKE (median, win rates, count of catastrophic stocks),
21-day QLIKE, the 99% one-day loss bound's breach rate with a Kupiec
test, and (added 2026-11-28) the COVERAGE of the 90% one-month band that
describe() publishes: the share of non-overlapping 21-session windows whose
summed log return landed inside +/-1.645 x sqrt(h21). That band assumes a
normal month and had never been checked; 90% is what it claims. A RISK model on price data: it predicts no return, is not a
pre-registered specification, and spends no K.

    python research/volatility_eval.py            # 150 drawn, seed 7
"""
from __future__ import annotations

import json
import math
import os
import random
import sys
import time
import warnings

import numpy as np
import pandas as pd
from scipy import stats

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
warnings.filterwarnings("ignore")

from qt import tickers as qtk
from qt import volatility as vol

SEED = int(os.environ.get("QT_VOL_SEED", "7"))
EXCLUDE_SEED = 20261126           # run 1's sample, excluded
N = int(os.environ.get("QT_VOL_N", "150"))
EVAL_START = pd.Timestamp("2021-01-04")
REFIT = 21
H = vol.HORIZON
OUT = os.environ.get("QT_VOL_OUT", "research/volatility_eval_results.json")
CATASTROPHE = 50.0                # a per-stock mean QLIKE this high is a blow-up


def kupiec(n, x, p=vol.TAIL):
    if n == 0:
        return float("nan")
    if x == 0:
        return float(stats.chi2.sf(-2 * n * math.log(1 - p), 1))
    ph = x / n
    lr = -2 * ((n - x) * math.log(1 - p) + x * math.log(p)
               - (n - x) * math.log(1 - ph) - x * math.log(ph))
    return float(stats.chi2.sf(lr, 1))


# ── one-month band SHAPES, 2026-11-29 (research/MONTHLY_BAND_COMPARISON.md) ──
# N: normal (ships). E: empirical 21-day quantiles. M: filtered historical
# Monte Carlo with EWMA feedback. All three are scaled by the same P_h21, so
# only the shape differs. Every input to E and M is dated before the forecast.
MC_PATHS = 2000
MIN_SHAPE_OBS = 100
BOOT_SEED, BOOT_REPS = 20261129, 2000


def shape_quantiles_empirical(r: pd.Series, ew: pd.Series, s: int) -> tuple:
    """E: 5th/95th percentile of past standardized whole months.

    Window j covers r[j..j+20] and is standardized by sqrt(21 x ew[j]),
    ew[j] using data to j-1. Only windows that END before position s
    (j + 20 <= s - 1) are used."""
    ret = r.to_numpy()
    e = ew.to_numpy()
    c = np.concatenate([[0.0], np.cumsum(ret)])
    j = np.arange(0, max(s - H + 1, 0))
    if len(j) == 0:
        return (np.nan, np.nan)
    sums = c[j + H] - c[j]
    z = sums / np.sqrt(H * e[j])
    z = z[np.isfinite(z)]
    if len(z) < MIN_SHAPE_OBS:
        return (np.nan, np.nan)
    return (float(np.quantile(z, vol.BAND)), float(np.quantile(z, 1 - vol.BAND)))


def shape_quantiles_mc(r: pd.Series, ew: pd.Series, s: int, rng) -> tuple:
    """M: 5th/95th percentile of MC_PATHS simulated months, standardized.

    Daily shocks drawn with replacement from r/sqrt(ew) before position s;
    variance updated by the EWMA recursion each simulated day, so a large
    draw raises the next day's risk. Sum standardized by sqrt(21 x ew[s])."""
    pool = (r / np.sqrt(ew)).iloc[:s].to_numpy()
    pool = pool[np.isfinite(pool)]
    h0 = float(ew.iloc[s])
    if len(pool) < MIN_SHAPE_OBS or not (np.isfinite(h0) and h0 > 0):
        return (np.nan, np.nan)
    h = np.full(MC_PATHS, h0)
    tot = np.zeros(MC_PATHS)
    for _ in range(H):
        rk = rng.choice(pool, MC_PATHS) * np.sqrt(h)
        tot += rk
        h = vol.LAMBDA * h + (1 - vol.LAMBDA) * rk ** 2
    z = tot / math.sqrt(H * h0)
    return (float(np.quantile(z, vol.BAND)), float(np.quantile(z, 1 - vol.BAND)))


def evaluate(r: pd.Series, ticker: str = "") -> dict:
    idx = r.index
    e0 = int(idx.searchsorted(EVAL_START))
    r2 = r ** 2
    ew = vol.ewma_var(r)
    elig = vol.diagnostics(r.iloc[:e0])["garch_eligible"]

    f = {k: pd.Series(np.nan, index=idx) for k in
         ("A_h", "A_q", "B_q", "C_h", "C_q", "P_h", "P_q", "C_h21", "P_h21")}
    gates = {"blocks": 0, "gjr_used": 0, "refused": {}}
    for s in range(e0, len(idx), REFIT):
        end = min(s + REFIT, len(idx))
        blk = idx[s:end]
        gates["blocks"] += 1
        # A, B: EWMA scale. FHS tail from EWMA-standardized returns to s-1.
        zq_ew = vol.fhs_quantile((r / np.sqrt(ew)).iloc[:s], vol.TAIL)
        f["A_q"][blk] = stats.norm.ppf(vol.TAIL)
        f["B_q"][blk] = zq_ew
        # C: unguarded GJR, own t quantile.
        from arch import arch_model
        try:
            fc = arch_model(r.iloc[:s], mean="Constant", vol="GARCH", p=1,
                            o=1, q=1, dist="t").fit(disp="off",
                                                    options={"maxiter": 300})
            h1, hs = vol.gjr_paths(r.iloc[:end], fc.params, s)
            nu = float(fc.params["nu"])
            f["C_h"][h1.index] = h1
            f["C_h21"][hs.index] = hs
            f["C_q"][blk] = (stats.t.ppf(vol.TAIL, nu) * math.sqrt((nu - 2) / nu)
                             if nu > 2 else np.nan)
        except Exception:                                # noqa: BLE001
            pass
        # P: the shipping policy.
        used = False
        if elig:
            g = vol.fit_gjr(r.iloc[:s])
            if g["ok"]:
                h1, hs = vol.gjr_paths(r.iloc[:end], g["params"], s)
                h1 = vol.floor_series(h1, r.iloc[:end]).reindex(h1.index)
                base = (r2.rolling(vol.TRADING_DAYS, min_periods=60).mean()
                        .shift(1)).reindex(hs.index)
                hs = pd.Series(np.fmax(hs.values, (H * vol.FLOOR_FRAC * base).values), index=hs.index)
                fixed = arch_model(r.iloc[:s], mean="Constant", vol="GARCH",
                                   p=1, o=1, q=1, dist="t").fix(g["params"])
                hin = vol.floor_series(pd.Series(
                    fixed.conditional_volatility ** 2, index=idx[:s]), r.iloc[:s])
                f["P_h"][h1.index] = h1
                f["P_h21"][hs.index] = hs
                f["P_q"][blk] = vol.fhs_quantile(r.iloc[:s] / np.sqrt(hin),
                                                 vol.TAIL)
                used = True
                gates["gjr_used"] += 1
            else:
                k = g["reason"].split(" ")[0]
                gates["refused"][k] = gates["refused"].get(k, 0) + 1
        if not used:
            f["P_h"][blk] = ew[blk]
            f["P_h21"][blk] = H * ew[blk]
            f["P_q"][blk] = zq_ew

    ev = idx[e0:]
    real21 = r2[::-1].rolling(H).sum()[::-1]
    # Summed log return over the same 21 sessions h21 forecasts (r[t..t+20]).
    ret21 = r[::-1].rolling(H).sum()[::-1]
    zb = stats.norm.ppf(1 - vol.BAND)
    out = {"eligible": bool(elig), "gates": gates, "n_eval": int(len(ev)),
           "zero_share": round(float((r.iloc[:e0] == 0).mean()), 4), "m": {}}
    specs = {"A": (ew, f["A_q"], H * ew), "B": (ew, f["B_q"], H * ew),
             "C": (f["C_h"], f["C_q"], f["C_h21"]),
             "P": (f["P_h"], f["P_q"], f["P_h21"])}
    for name, (h, q, h21) in specs.items():
        h, q, h21 = h.reindex(ev), q.reindex(ev), h21.reindex(ev)
        y, y21 = r2.reindex(ev), real21.reindex(ev)
        ok = h.notna() & (h > 0)
        ql = float((np.log(h[ok]) + y[ok] / h[ok]).mean())
        m21 = ok & h21.notna() & (h21 > 0) & y21.notna()
        m21 &= pd.Series(np.arange(len(ev)) % 5 == 0, index=ev)
        ql21 = float((np.log(h21[m21]) + y21[m21] / h21[m21]).mean())
        okq = ok & q.notna()
        bound = q[okq] * np.sqrt(h[okq])
        x = int((r.reindex(ev)[okq] < bound).sum())
        n = int(okq.sum())
        # Non-overlapping windows only (every H-th session), so each month
        # counts once and the coverage share is not inflated by overlap.
        mb = h21.notna() & (h21 > 0) & ret21.reindex(ev).notna()
        mb &= pd.Series(np.arange(len(ev)) % H == 0, index=ev)
        half = zb * np.sqrt(h21[mb])
        inside = (ret21.reindex(ev)[mb].abs() <= half)
        out["m"][name] = {"qlike": ql, "qlike21": ql21, "n": n,
                          "exceed": x / n if n else None,
                          "kupiec_p": kupiec(n, x),
                          "band_n": int(mb.sum()),
                          "band_inside": int(inside.sum()),
                          "band_low_breach": int((ret21.reindex(ev)[mb] < -half).sum())}

    # Shapes N / E / M on the policy's scale, at the same non-overlapping
    # months, kept only where all three exist so they are scored on one set.
    import zlib
    h21 = f["P_h21"].reindex(ev)
    rows = []
    pos = {d: i for i, d in enumerate(idx)}
    for k, t in enumerate(ev):
        if k % H or not (np.isfinite(h21[t]) and h21[t] > 0) or not np.isfinite(ret21[t]):
            continue
        s = pos[t]
        rng = np.random.default_rng([BOOT_SEED, zlib.crc32(ticker.encode()), s])
        eq = shape_quantiles_empirical(r, ew, s)
        mq = shape_quantiles_mc(r, ew, s, rng)
        if not all(np.isfinite(eq)) or not all(np.isfinite(mq)):
            continue
        sd = math.sqrt(h21[t])
        y = float(ret21[t])
        row = {"date": str(t.date())}
        for nm, (lo, hi) in (("N", (-zb, zb)), ("E", eq), ("M", mq)):
            row[nm] = (int(y < lo * sd), int(y > hi * sd))      # (below, above)
        row["q"] = {"E": [round(eq[0], 4), round(eq[1], 4)], "M": [round(mq[0], 4), round(mq[1], 4)]}
        rows.append(row)
    out["shapes"] = rows
    return out


def _shape_metrics(rows: list) -> dict:
    """coverage, below, above for each shape over a list of window rows."""
    n = len(rows)
    out = {}
    for nm in ("N", "E", "M"):
        lo = sum(x[nm][0] for x in rows)
        hi = sum(x[nm][1] for x in rows)
        out[nm] = {"n": n, "cov": (n - lo - hi) / n if n else float("nan"),
                   "below": lo / n if n else float("nan"),
                   "above": hi / n if n else float("nan")}
    return out


def shape_decision(stocks: dict, label: str) -> dict:
    """The pre-stated rule, scored on whatever sample this run is."""
    allr = [dict(x, el=v["eligible"]) for v in stocks.values() for x in v.get("shapes", [])]
    thin = [x for x in allr if not x["el"]]
    if not allr or not thin:
        print(f"\n── SHAPES {label}: not enough windows")
        return {}
    mA, mT = _shape_metrics(allr), _shape_metrics(thin)
    print(f"\n── ONE-MONTH BAND SHAPE, {label}: {len(allr)} windows, "
          f"{len({x['date'][:7] for x in allr})} calendar months, {len(stocks)} stocks "
          f"({len(thin)} windows on not-eligible names)")
    for nm in ("N", "E", "M"):
        a, t = mA[nm], mT[nm]
        print(f"  {nm}  held {a['cov']:.1%} (claims 90%)  below {a['below']:.1%}  "
              f"above {a['above']:.1%}  | not-eligible: held {t['cov']:.1%}, "
              f"below {t['below']:.1%} (claims 5%)")
    months = sorted({x["date"][:7] for x in allr})
    by_m = {m: [x for x in allr if x["date"][:7] == m] for m in months}
    rng = np.random.default_rng(BOOT_SEED)

    def errs(rows):
        a, t = _shape_metrics(rows), _shape_metrics([x for x in rows if not x["el"]])
        return {nm: (abs(a[nm]["cov"] - 0.90), abs(t[nm]["below"] - 0.05),
                     abs(a[nm]["above"] - 0.05)) for nm in ("N", "E", "M")}
    base = errs(allr)
    boots = []
    for _ in range(BOOT_REPS):
        pick = rng.choice(len(months), len(months))
        rows = [x for i in pick for x in by_m[months[i]]]
        if any(not x["el"] for x in rows):
            boots.append(errs(rows))
    res = {"n_windows": len(allr), "metrics_all": mA, "metrics_not_eligible": mT, "candidates": {}}
    for nm in ("E", "M"):
        ia = [b["N"][0] - b[nm][0] for b in boots]
        ib = [b["N"][1] - b[nm][1] for b in boots]
        ci_a = (float(np.quantile(ia, 0.05)), float(np.quantile(ia, 0.95)))
        ci_b = (float(np.quantile(ib, 0.05)), float(np.quantile(ib, 0.95)))
        better_a = base[nm][0] < base["N"][0]
        better_b = base[nm][1] < base["N"][1]
        c_ok = base[nm][2] <= base["N"][2] + 0.010
        sig = ci_a[0] > 0 or ci_b[0] > 0
        q = better_a and better_b and c_ok and sig
        res["candidates"][nm] = {"better_a": better_a, "better_b": better_b, "c_ok": c_ok,
                                 "ci_improve_a": ci_a, "ci_improve_b": ci_b, "qualifies": q}
        print(f"  {nm} vs N: (a) error {base[nm][0]:.2%} vs {base['N'][0]:.2%}, improvement "
              f"90% CI [{ci_a[0]:+.2%}, {ci_a[1]:+.2%}]  (b) {base[nm][1]:.2%} vs "
              f"{base['N'][1]:.2%}, CI [{ci_b[0]:+.2%}, {ci_b[1]:+.2%}]  (c) {base[nm][2]:.2%} "
              f"vs {base['N'][2]:.2%}  -> {'QUALIFIES' if q else 'does not qualify'}")
    qE, qM = res["candidates"]["E"]["qualifies"], res["candidates"]["M"]["qualifies"]
    if qE and qM:
        ia = [b["E"][0] - b["M"][0] for b in boots]
        ib = [b["E"][1] - b["M"][1] for b in boots]
        m_over_e = (base["M"][0] < base["E"][0] and base["M"][1] < base["E"][1]
                    and np.quantile(ia, 0.05) > 0 and np.quantile(ib, 0.05) > 0)
        pick = "M" if m_over_e else "E"
    else:
        pick = "E" if qE else "M" if qM else "N"
    res["rule_picks"] = pick
    print(f"  RULE PICKS: {pick}" + ("  (N stays)" if pick == "N" else ""))
    return res


def main() -> None:
    panel = qtk.read_csv("data/universe/v29_universe_pit.csv")
    panel["date"] = pd.to_datetime(panel["date"])
    pool = sorted(set(panel.loc[panel["date"] >= "2020-12-31", "ticker"]))
    random.seed(EXCLUDE_SEED)
    run1 = set(random.sample(pool, 150))
    fresh = [t for t in pool if t not in run1]
    # Holdout for the band-shape comparison: also exclude seed 7's draw of
    # 150 (the development sample), so the two never share a stock.
    if os.environ.get("QT_VOL_EXCLUDE_DEV") == "1":
        random.seed(7)
        dev = set(random.sample(fresh, 150))
        fresh = [t for t in fresh if t not in dev]
        print(f"[vol] development sample (seed 7, 150) excluded")
    random.seed(SEED)
    sample = random.sample(fresh, N) + ["SPY", "IWM"]
    print(f"[vol] pool {len(pool)}, run-1 excluded {len(run1)}, drawn {N} "
          f"(seed {SEED}) + SPY, IWM")

    import yfinance as yf
    raw = yf.download(sample, start="2015-06-01", end="2025-09-01",
                      auto_adjust=True, progress=False, threads=True,
                      group_by="column")
    close = raw["Close"]
    res, skipped, t0 = {}, {}, time.time()
    for i, tk in enumerate(sample, 1):
        if tk not in close.columns:
            skipped[tk] = "no price data"
            continue
        r = vol.log_returns_pct(close[tk])
        if len(r) < 1200 or r.index[0] > pd.Timestamp("2019-06-01"):
            skipped[tk] = "history too short to evaluate from 2021"
            continue
        try:
            res[tk] = evaluate(r, tk)
        except Exception as e:                            # noqa: BLE001
            skipped[tk] = f"error {type(e).__name__}: {e}"
        if i % 25 == 0:
            print(f"[vol] {i}/{len(sample)}  {time.time() - t0:.0f}s")

    stocks = {k: v for k, v in res.items() if k not in ("SPY", "IWM")}
    print(f"\n[vol] evaluated {len(stocks)} stocks; skipped {len(skipped)}")

    def summary(group, label):
        if not group:
            return
        print(f"\n── {label}: {len(group)} stocks")
        for m in "ABCP":
            q = np.array([v["m"][m]["qlike"] for v in group.values()])
            q21 = np.array([v["m"][m]["qlike21"] for v in group.values()])
            ex = np.array([v["m"][m]["exceed"] for v in group.values()
                           if v["m"][m]["exceed"] is not None])
            kp = np.array([v["m"][m]["kupiec_p"] for v in group.values()
                           if v["m"][m]["exceed"] is not None])
            beatB = np.mean([v["m"][m]["qlike"] < v["m"]["B"]["qlike"]
                             for v in group.values()])
            bn = sum(v["m"][m].get("band_n", 0) for v in group.values())
            bi = sum(v["m"][m].get("band_inside", 0) for v in group.values())
            bl = sum(v["m"][m].get("band_low_breach", 0) for v in group.values())
            print(f"  {m}  QLIKE median {np.nanmedian(q):7.4f}  "
                  f"blow-ups {int(np.sum(q > CATASTROPHE)):>2}  "
                  f"beats EWMA {beatB:4.0%}  | 21d median "
                  f"{np.nanmedian(q21):7.4f}  | 99% breach median "
                  f"{np.median(ex):.2%}  Kupiec-rejected {np.mean(kp < 0.05):4.0%}"
                  f"  | 90% band held {bi / bn if bn else float('nan'):.1%} of {bn}"
                  f" (below: {bl / bn if bn else float('nan'):.1%}, claims 5%)")
    summary(stocks, "ALL")
    summary({k: v for k, v in stocks.items() if v["eligible"]}, "GARCH-ELIGIBLE")
    summary({k: v for k, v in stocks.items() if not v["eligible"]},
            "NOT ELIGIBLE (policy = EWMA-FHS)")
    for tk in ("SPY", "IWM"):
        if tk in res:
            v = res[tk]["m"]
            print(f"  {tk}: " + "  ".join(
                f"{m} q{v[m]['qlike']:.3f} breach {v[m]['exceed']:.2%} "
                f"band {v[m]['band_inside']}/{v[m]['band_n']}"
                for m in "ABCP"))
    g = [v["gates"] for v in stocks.values() if v["eligible"]]
    if g:
        used = sum(x["gjr_used"] for x in g)
        blocks = sum(x["blocks"] for x in g)
        refused = {}
        for x in g:
            for k, n in x["refused"].items():
                refused[k] = refused.get(k, 0) + n
        print(f"\n  eligible stocks: GJR used in {used} of {blocks} refit "
              f"blocks ({used / blocks:.0%}); refused: {refused}")
    shapes = shape_decision(stocks, f"seed {SEED}")
    os.makedirs(os.path.dirname(OUT) or ".", exist_ok=True)
    json.dump({"seed": SEED, "results": res, "skipped": skipped, "shapes": shapes},
              open(OUT, "w", encoding="utf-8"), indent=1)
    print(f"\n[vol] wrote {OUT}. No return predicted, K unchanged.")


if __name__ == "__main__":
    main()
