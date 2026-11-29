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

---

## Result, 2026-11-29: N stays

Logs: `research/volatility_band_shapes_2026-11-29_dev_seed7.log` and
`research/volatility_band_shapes_2026-11-29_holdout_seed11.log`. Same code,
same rule, run once each.

**Holdout (seed 11, decisive): 187 stocks, 10,285 monthly windows, 55 calendar months**

| | held (90%) | below (5%) | above (5%) | not-eligible: held | not-eligible: below |
|---|---|---|---|---|---|
| **N** | **90.5%** | 5.0% | 4.5% | 89.2% | 5.8% |
| E | 91.2% | 4.3% | 4.5% | 89.3% | 5.2% |
| M | 92.5% | 3.9% | 3.7% | 91.4% | 4.4% |

* **E:** better on thin names' low side (b), 0.18% vs 0.79% error, but the
  interval [−0.53%, +0.90%] includes zero, and it is **worse** overall (a),
  1.16% vs 0.45%. Does not qualify.
* **M:** too wide. It over-covers (92.5%), worse on (a) with an interval of
  [−2.25%, −0.90%] that excludes zero *against* it, and 0.85 points worse on
  (c). Does not qualify.
* **Rule picks N.**

**Development (seed 7, not decisive): 94 stocks, 5,170 windows.** N held
89.2%, with 7.1% below on not-eligible names. On this sample the rule would
have picked E. It did not hold up on the holdout, which is why the decision
was fixed to the holdout before either ran.

**What changed in the picture.** The 2026-11-28 figure (88.8%, 7.2% below
for thin names) came from 35 stocks. With 94 and then 187, the bell curve
holds **89.2% and 90.5%**. On the larger, untouched sample it is close to
what it claims. The thin-name downside shortfall shrinks to **5.8% below
against 5%**. M's extra width comes from its EWMA re-standardization: a
noisy variance estimate inflates the standardized shocks, the same Jensen
effect visible on synthetic normal data (−1.81 / +1.65 rather than ±1.645).

**Against the prior** (E 35%, M 30%, neither 55%): neither qualified.
