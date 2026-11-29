# Which shape for the one-month band? Bell curve vs empirical vs Monte Carlo

**Written 2026-11-29, before any of the comparison code existed and before
any coverage number for E or M was seen.** A risk description on price data:
it predicts no return, is not a pre-registered trading specification, and
spends no K. It decides only what shape the dashboard draws around the
one-month volatility figure.

## Why

`describe()` publishes a 90% one-month band: ±1.645 × √h21, which assumes a
normal month. Measured 2026-11-28 (`research/volatility_band_coverage_2026-11-28.log`,
seed 7, **35 stocks, 1,925 monthly windows**): the shipping policy held
**88.8%**, with **6.1%** below the band (5% claimed). Not-eligible (EWMA)
names: 87.4% held, **7.2%** below. A small sample; the question is whether a
different *shape* does better.

## The three candidates, same scale

All three use the shipping policy's own one-month variance, `P_h21`
(guarded GJR where eligible, 21 × EWMA otherwise). **Only the shape around
it differs**, so this tests the shape and nothing else.

| | band = [lo, hi] × √P_h21 | shape from |
|---|---|---|
| **N** | lo = −1.645, hi = +1.645 | the normal distribution (ships today) |
| **E** | 5th and 95th percentiles of past standardized 21-day returns | each stock's own history of whole months: every 21-session window that *ended before* the forecast date, summed log return ÷ √(21 × EWMA variance at its start) |
| **M** | 5th and 95th percentiles of 2,000 simulated months, ÷ √(21 × EWMA now) | filtered historical simulation: daily shocks drawn with replacement from the stock's own EWMA-standardized returns *before* the forecast date, variance updated each simulated day by the EWMA recursion (λ 0.94), so a big shock raises the next day's risk |

E and M are asymmetric where the stock's history is. Nothing in E or M is
fitted to the outcomes being scored; there is no parameter to tune.

## Samples

* **Development: seed 7**, the sample that found the shortfall. Reported, not decisive.
* **Holdout: seed 11, 300 drawn**, excluding run 1's 150 (seed 20261126) and
  seed 7's draw. **The decision is taken on the holdout alone.**

Windows: non-overlapping 21-session months from 2021-01-04, as the existing
coverage test counts them.

## Decision rule, fixed now

Scored on the **holdout**:

* (a) |overall coverage − 90%|
* (b) |share below the band − 5%| among **not-eligible** names (where the
  shortfall was)
* (c) |share above the band − 5%| overall, so a band cannot win (b) just by
  sliding down

A candidate **replaces N only if**, on the holdout, it is **better than N on
(a) and on (b)**, **no more than 1.0 point worse on (c)**, **and** the
month-clustered bootstrap 90% interval of its improvement on (a) or on (b)
excludes zero (2,000 resamples of calendar months, seed 20261129). Otherwise
**N stays**, and the page keeps saying how far it is off.

If both E and M qualify, **E ships** (no randomness, no runtime) unless M
beats E on both (a) and (b) with the same interval excluding zero.

## Prior, as numbers

* P(E qualifies) = **35%**
* P(M qualifies) = **30%**
* P(neither qualifies, N stays) = **55%**

Reason: monthly sums are closer to normal than daily returns, and the scale
already carries volatility clustering, so the room left is mostly the
downside tail of thin names. The development sample's shortfall is 1.2
points on 1,925 windows, which is near the noise.

## What it will not do

Change the scale (the one-month volatility figure), the 1-day 99% bound, or
any threshold in `qt/volatility.py`. If a candidate qualifies, putting it in
`qt/volatility.py` is a separate, reviewed change with its own validator
checks.
