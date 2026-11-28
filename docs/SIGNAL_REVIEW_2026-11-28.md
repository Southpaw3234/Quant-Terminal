# Signal review, 2026-11-28 — groundwork, candidates, and what the rules allow

**Status: ⚪ DRAFT. Nothing is declared. No prior is signed. No return was
computed. K is unchanged (v27 3/5, v29 2/3).** The only data touched was a
count of how many sessions of price history each candidate instrument has
(§C24, below), which measures availability, not outcome.

This answers one question from the operator: *what would it take for this
project to become a source of trading or investing signals?* Section A of
that review (the dashboard and risk figures) landed in commit `0a45a87`.
This document covers the rest:

* **B** — the groundwork any signal needs, and what already exists.
* **C** — six candidate signals, each with its data, its slot and its blocker.
* **D** — whether the rules need to change for any of them.

⚠️ Per CLAUDE.md §3, every candidate below still needs its **prior signed by
the operator, as a number, before any code computes a return.** Nothing
here proposes a prior. The project's record is the reference point: five of
five reads NOT MET, signed priors of 10–25%.

---

## B. Groundwork

| # | Need | What exists | Gap |
|---|---|---|---|
| 13 | Trading costs | 75 bp round trip on turnover (V29, `qt/calendar_time.apply_costs`); 50 bp in the tax-loss draft; Corwin–Schultz spread estimator (`qt/liquidity.py`); fill reconciliation that may not retune the assumption (`qt/reconcile.py`) | v27 event studies measure **gross** abnormal returns. Fine for "is there an effect", not for "is it tradeable". Any new event spec should carry a net criterion. |
| 14 | Companies that failed | `event_study.py` classifies `ok / unmatured / delisted` and exits at the last trade | 🔑 **The price source cannot see them.** yfinance serves no history for companies that stopped trading: 838/838 tickers complete in the listing-deficiency rehearsal (run 42954385237), 1,359/1,359 in the tax-loss rehearsal (run 43671860047). Every small-cap sample here is survivors. The delisting code is correct and never receives a delisting. **This is the single largest gap**, and it also affects the dashboard's base rates, which are survivor-biased. |
| 15 | An untouched final window | None. Every programme reads its whole sample at once. | Any new specification should reserve its last 24 months, opened only after every other criterion is recorded. |
| 16 | Paper, then small live | `qt/execution.py`, `qt/guards.py`, `data/paper_trades/`, `qt/reconcile.py` (built for v25/V29, now idle) | Reusable as is. A stop rule (e.g. "halt if live tracking error vs the backtest exceeds X over Y months") must be declared with the specification, not after. |
| 17 | Capacity | ADV screens in the universe builders | No capacity figure. A specification on small caps should report dollars deployable at ≤10% of ADV. Irrelevant for the ETF candidates. |
| 18 | A bug found after a read | Anti-deferral (CLAUDE.md §3.3): a spent read is never re-run | See D2. |

**What it would take to close 14:** a price source that includes companies
that stopped trading, with their final (delisting) returns. Options are paid:
CRSP (academic), Norgate Data, Sharadar/Nasdaq Data Link, EODHD. That is a
cost decision for the operator. The alternative already used once is to
**pre-register a penalty** for the missing names (the tax-loss draft's
criterion 9: phantom positions at −100%).

---

## C. Candidates

Ordered from most to least ready. "Slot" is the programme whose K the read
would spend.

### C21. Tax-loss selling reversal — **ready except for one step**

`docs/V27_SPEC4_TAX_LOSS_REVERSAL.md`. Selection code, validator, count-only
rehearsal, input fingerprint and reality-check bar (0.0167) are done. It
pre-registers a survivorship penalty instead of buying data.
**Slot:** v27 #4 (terminal 2027-03-31). **Blocker:** the operator's signed
prior, committed before the read (§⑨ step 4). The draft itself notes that
a prior above the project's 15% baseline would need an argument it does not
make.

### C24. Allocation signals on funds and indices — **feasible, needs a new programme**

Funds and broad indices have no survivor problem in the sense of §B14
(though choosing funds that exist today is a mild selection effect to state).
Availability, counted 2026-11-28, no returns computed:

| Instrument | First session | Years |
|---|---|---|
| S&P 500 index (^GSPC) | 1927-12-30 | 98.6 |
| Russell 2000 (^RUT) | 1987-09-10 | 39.2 |
| SPY | 1993-01-29 | 33.8 |
| IWM | 2000-05-26 | 26.5 |
| EFA / EEM | 2001 / 2003 | 25.2 / 23.6 |
| IEF, TLT | 2002-07-30 | 24.3 |
| GLD / VNQ / DBC | 2004 / 2004 / 2006 | 22.0 / 22.1 / 20.8 |

**C24a — volatility targeting.** Scale exposure to the S&P 500 by
`target / forecast`, the forecast from `qt/volatility.py` refit on past data
only, capped (declared cap, e.g. 1.5× and 1.0× as two counted variants).
Published 2017 (Moreira & Muir); **the honest out-of-sample period is after
publication**, ~2017-07 → 2026-11, of which the last 24 months would be the
held-back window. Compare with buy-and-hold at the **same average exposure**
(otherwise a lower-risk portfolio "wins" by holding less). Plausible
criteria in the house shape: Sharpe difference with HAC standard errors at a
declared bar; max drawdown no worse than the comparison; positive in each
third; 5 bp per unit of turnover.

**C24b — trend following across assets.** 12-month time-series momentum on
the eight funds above, monthly, volatility-scaled. Published 2012 (Moskowitz,
Ooi & Pedersen); post-publication sample ~2012-07 → 2026-11. Same criteria
shape, against an equal-weight or 60/40 comparison declared in advance.

**C24c — long-horizon valuation (CAPE).** **Not recommended as a test.** At
5–10-year horizons there are roughly ten independent observations in a
century; no threshold could be passed honestly. Keep it as a description on
the dashboard if wanted.

**Slot:** none fits. v27 is event studies; v29 is small-cap value. These
need a new programme — see D1.

### C22. Year-over-year change in 10-K text — **feasible, large build, survivor-biased returns**

LIBRARIAN today diffs a short list of declared phrases. The published version
("Lazy Prices") measures similarity of whole sections year over year. EDGAR
serves full 10-K history free, so the signal side is buildable (weeks, not
days). The return side inherits §B14. **Blockers:** the build, and either
survivor-free prices or a pre-registered penalty. **Slot:** a v27 slot (5/5)
if framed as an event class.

### C19. Earnings-jump reversal as an avoidance filter — **contaminated**

`pead_8k_car_v3` found −3.81% over 63 bars after a ≥ +5% earnings reaction
(t = −4.04, n = 1,025). That result is now known, so the same 2015–2025
ledger cannot test it. A clean test needs **disjoint** data: events after
2025-09-02 (about a year away from a usable n) or before 2015 (8-K Item 2.02
exists from 2004, but survivorship worsens further back). **Recommendation:**
record it as a described pattern; revisit when ~2 years of new events exist.

### C21b. Index deletions, spin-offs — **data-blocked**

Index deletions need historical S&P 600 / Russell membership (paid). Spin-offs
are findable free (Form 10-12B on EDGAR) but small spin-offs are exactly the
names §B14 loses.

### C20. Listing-rule warnings — **structurally blocked**

Abandoned 2026-11-11 before declaration (`docs/V27_SPEC4_LISTING_DEFICIENCY.md`):
the universe's $2 price floor removes the population (Nasdaq's bid-price rule
fires below $1), and the data has no delistings. Not fixable by a rule change.

### C23. A combined score of weak signals — **not possible on existing data**

Every component's ledger has been read or forfeited to description. A
combination built from them would be fitted to known outcomes.

---

## D. Do the rules need to change?

### D1. For C24 (allocation signals): **yes.**

CLAUDE.md §0 says the trading programme is closed and forbids proposing
"successor strategies". v27 and v29 continued as pre-registered research
after that verdict, so research under a K budget is evidently allowed — but
C24 fits neither programme's scope. It needs, before any code computes a
return:

1. An amendment to CLAUDE.md §0, written and committed by the operator,
   naming the new programme and its scope (e.g. "v30 — allocation: exposure
   rules on broad funds; no single-stock selection").
2. Its own registry file, K budget (suggest 3: C24a ×2 cap variants, C24b),
   family bar (0.05/3 = 0.0167 by the house convention), terminal date, and
   the 24-month held-back window from §B15.
3. Signed priors, one per specification.

### D2. For a bug found after a read (B18): **recommended, not required.**

Anti-deferral stops a search from re-reading until it likes a number. It
also makes a mechanical bug permanent. A narrow amendment keeps the first
property and fixes the second:

> **Errata re-run.** If a defect in the *measurement code* (not in the
> specification, threshold or data choice) is found after a read, the read
> may be re-run once with the fix. The original verdict stands and the slot
> stays spent; the corrected result is recorded beside it as `erratum`, and
> can never convert NOT MET into MET. It exists so the record is correct,
> not so the verdict can change.

### D3. For C21 (tax-loss): **no.** It fits v27 slot #4 under the current rules.

### D4. For C19, C20, C22, C21b: **not a rule question.** They are gated by
data (survivor-free prices, index membership), which is a spending decision.

### Summary

| Candidate | Ready? | Gate |
|---|---|---|
| C21 tax-loss | yes | operator's signed prior |
| C24a vol targeting | design only | D1 amendment + new registry + prior |
| C24b trend | design only | D1 amendment + new registry + prior |
| C22 10-K text | no | build + survivor-free data or penalty |
| C19 earnings reversal | no | needs disjoint data (~2 years) |
| C20, C21b, C23 | no | data that is not owned / already consumed |
