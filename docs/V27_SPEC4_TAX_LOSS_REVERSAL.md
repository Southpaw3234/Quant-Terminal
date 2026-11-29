# Specification #4 — tax-loss selling reversal

**Status:** 🔵 **DECLARED 2026-11-28 as `tax_loss_reversal_v1`; prior signed
first, the same day (10%, §⑨). Unread. K is 3/5 and untouched — a declaration
spends nothing; the read will be 4/5.** The input fingerprints were re-taken at
declaration and match those noted on 2026-11-15. The availability rehearsal showed the universe cannot
contain departures that have no price history (§⓿). The operator chose to
**pre-register a bound** for that gap rather than buy data: it is criterion 9
in §⑧. What still has to happen before declaring is in §⑨.

This occupies the slot vacated by `docs/V27_SPEC4_LISTING_DEFICIENCY.md`,
which was abandoned on 2026-11-11 before declaration when its availability
rehearsal showed the sample contained survivors rather than the deficiency
population. No slot was spent there and none is spent here. Declaring is
what costs K; everything in this document is free.

---

## ⓿ The availability rehearsal, 2026-11-15: nothing died, and nothing is missing

Run `43671860047`, count-only, over the book built by run `42977153884`. No
return was computed, the Referee was not consulted, K is unchanged.

| | |
|---|---|
| cycles carrying a book | **10 of 10** |
| positions | **2,453** across 1,359 distinct tickers |
| tickers with a usable price history | **1,359 of 1,359** |
| tickers with no history delivered | **0** |
| positions that stopped trading inside their holding window | **0 of 2,453** |

🔑 **That last row is not a result. It is a measurement of the universe.**

This book is the worst-performing quintile of a microcap universe, formed
every December for ten years. Some of those companies went to zero. A book
of 2,453 such positions in which not one stopped trading while held, and in
which not one ticker is missing a price history, was not drawn from the
companies that existed at the time. It was drawn from the ones that still
trade.

The consequence is not a small bias. The hypothesis in §② is that December's
losers REBOUND in January. The losers that did not rebound — the ones that
delisted — are exactly the ones this universe cannot contain. Measuring the
rebound on what is left measures it on the survivors of the thing being
tested, and it would flatter the result in the one direction this
specification hopes for.

**This is the same defect that retired this slot's previous occupant**
(`docs/V27_SPEC4_LISTING_DEFICIENCY.md` §⓿: 838 of 838 priced, 0 of 2,507
delisted). It is a property of `data/universe/v29_universe_pit.csv` and the
price layer under it, not of either specification, and it will be found
again by anything that conditions on distress.

### The rehearsal reported this as `status ok`

That is recorded here because it is the more useful half of the finding.
The rehearsal had a survivorship guard. It asked whether ANY series ends
before the last session; three of 1,359 do, so it passed, printed `ok`
beside every cycle, and described the zero as *"the tail the declaration
must price, not a defect"* — a sentence written on the assumption the
number would not be zero.

The guard was testing whether the price layer can see some series end
somewhere. The question that matters is whether a position that died while
it was HELD shows up at all, as a death or as a missing ticker.
`rehearse_tax_loss_availability.survivorship_refusal` now asks that, and
this exact result — 2,453 priced, 0 dead, 0 missing — is a refusal with
exit 5. `validate_extract_tax_loss.py` pins it.

### ⚠️ Correction, 2026-11-15: the roster WAS already joined

The paragraphs above say the book "was not drawn from the companies that
existed at the time", and an earlier version of this section said the
delisted roster was "not yet joined to the panel". **That was wrong, and it
overstated the defect.** `build_universe_v29.py` has admitted roster names
since the panel was built. Joining the roster to this book
(`rehearse_tax_loss_availability.roster_exposure`) gives:

| | |
|---|---|
| tickers held | 1,359 |
| of those, in the delisted roster | **335** (152 continued over the counter, 143 still listed, 40 identity mismatch) |
| positions leaving their exchange INSIDE a holding window | 5 |
| positions leaving within a year after exit | 53 |

So the universe does contain delistings. The ones it contains continued
over the counter, their price series never ends, and that is the path a
holder really had — which is why "stopped trading" reads zero.

**What is actually absent** is every departure the price source no longer
carries at all: 518 rows of `delisted_roster_2015.csv` with status
`no-data`. They cannot be screened point-in-time, because eligibility is
defined on price and volume and there is none. No free source prices them;
the second one tried (Stooq) refuses scripted access outright.

### Why each unpriceable name left

`classify_departures.py` reads each company's own filing history on
data.sec.gov and applies stated, mechanical rules. All 518 resolved; no
lookup failed. `data/universe/departures_classified.csv` holds the rows.

| reads as | all 518 | inside the panel window (385) |
|---|---|---|
| **adverse** — bankruptcy, delisted for cause, deregistered | 155 | 127 |
| **benign** — acquired, SPAC redeemed, fund merged | 212 | 127 |
| **not a departure** — still listed, exchange transfer, kept reporting | 131 | 117 |
| unknown | 20 | 14 |

Two things follow, and neither was known before this was counted.

1. **"No-data" is not "died".** A quarter of these rows are not departures
   at all: a Form 25 removes one security or one venue, and the company
   carried on. Of the real departures inside the window, the adverse and
   the benign are **even — 127 each**. Missing bankruptcies flatter a
   result; missing acquisitions understate one. The bias this universe
   carries has two signs, not one.

2. **For THIS book the gap is small in count.** Across the ten holding
   windows, 52 unpriceable departures were filed. Nineteen are not
   departures and three are unknown, leaving **13 adverse and 17 benign** —
   against 2,453 positions. Even if every one of the 13 had been eligible
   and in the worst quintile, that is about half a percent of the book.

⚠️ **Two limits on that second point, both real.** The roster is thin
before 2023 — 6 to 26 unpriceable rows a year from 2015 to 2022 against
113 and 165 in 2024 and 2025 — because EDGAR drops the ticker from an old
filer's name and the roster is found by ticker; so the early cycles are
under-counted by an unknown amount. And the six-week holding window is
short: a name that fails in March is not in "departures during a window",
though it was a loser in December.

### What it would take

Either of two things, and the choice is the operator's:

* **Price the gap.** A survivorship-free dataset with delisted names and
  their final prices. Not free. This is the only route to a number with no
  caveat.
* **Pre-register the bound.** Declare, before the read, how the result is
  restated if N phantom positions at a total loss are added per cycle, and
  what N is taken to be. `qt.measurement.survivorship_sensitivity` already
  exists for this. The read then carries its own worst case instead of an
  unquantified warning.

**Chosen, 2026-11-15: pre-register the bound.** It is criterion 9 in §⑧,
and its arithmetic is `phantom_count` and `phantom_restated` in
`rehearse_tax_loss_availability.py`, pinned by `validate_extract_tax_loss.py`.
The question about the reality-check bar was then settled the same day:
**0.0167**, the stricter of the two (§⑤, §⑧ criterion 8).

No slot was spent learning any of this. That is what the rehearsal is for.

---

## ① What the record already rules out

Five reads, no finding. They are not five independent failures — they share
a shape, and the shape is what this specification is chosen against.

| read | result | how it died |
|---|---|---|
| `form4_cluster_buy_v1` | +1.76%, t 1.16 | nothing there |
| `form4_cluster_buy_v2` | +1.19%, t 0.62 | median **−4.49%**, 40% positive |
| `pead_8k_car_v3` | −3.81%, t −4.04 | wrong sign, decisively |
| `value_ebit_ev_v1` | — | stability: first third ≤ 0 |
| `value_ebit_ev_v2` | — | stability: first third ≤ 0 |

Two lessons are load-bearing here, and both come from the record rather than
from theory.

**🔑 THE MEAN WAS CAPTURED BY A TAIL.** Spec #2 cleared its mean bar at
+1.19% while the *typical* event lost 4.49%. Forty events out of 406 held
seven times the entire positive mass; strip them and the other 366 average
−8.05%. A criterion set that tests only the mean will hand a pass to a
losing strategy with a lottery ticket attached. §⑦ fixes that with a median
bar, and it is the single most important difference between this
specification and the three that preceded it.

**🔑 THREE OF FIVE DIED ON STABILITY.** An effect present in one stretch of
the sample and absent in another. In each case stability was an *accident*
of the sample being long enough to split. Here recurrence is the hypothesis
itself (§⑥), so the same test becomes a direct question rather than an
afterthought.

Spec #2's own tail analysis wrote the prescription this specification is
answering:

> A third specification must have a mechanism where the MEDIAN outcome is
> positive — slow information diffusion or a mechanical flow, not a
> fundamental bet on survival.

Post-earnings drift was tried as spec #3 and failed hard. What remains from
that sentence is **mechanical flow**.

---

## ② The hypothesis

A taxable holder sitting on a loss has a reason to sell that has nothing to
do with what they think the stock is worth: realising the loss before
31 December reduces that year's tax bill. The deadline is statutory, the
holder has no discretion about *when*, and the selling is therefore
concentrated into the last weeks of the calendar year and falls hardest on
the names already down most.

In January that pressure is simply absent. Not reversed by buyers with a
view — absent. The same supply that had to clear by 31 December does not
exist on 2 January.

**The claim:** within a universe too small for arbitrage capital to work in,
the names most exposed to year-end loss realisation are priced below the
benchmark in late December and recover relative to it through January.

Why this belongs to the **constrained, not uninformed** family, which is
what §⑤ of the abandoned sketch argued for:

- **The constraint is the tax code.** It does not get competed away, because
  the sellers are not trying to beat the market. They are trying to book a
  loss before a date. An information edge disappears once published; a
  deadline does not.
- **It recurs on a schedule.** Every December, for as long as the tax year
  ends on 31 December.
- **It is strongest exactly where arbitrage capital cannot go.** The V29
  panel screens to $50k–$5M ADV. A fund that could absorb this supply cannot
  put meaningful money to work at that size — which is the entire premise of
  the V29 programme, applied here more cleanly than it applied to value.

### ⚠️ The objection that has to be stated, not buried

**This is the most heavily studied calendar anomaly in equities.** The
January effect has been in the literature since the 1970s and has been
widely reported as having decayed. That is a real mark against the prior and
it is why the signed prior in §⑨ should be low.

The counter-argument is specific rather than hopeful: published decay
studies are overwhelmingly run on universes that institutions can trade. The
V29 band is below that. This specification is not a claim that the January
effect is undiminished — it is a claim that it survives in the part of the
market where the arbitrage that killed it elsewhere cannot operate. If it
does not survive there either, that is a clean negative and worth knowing.

---

## ③ 🔑 The selection rule conditions on a calendar and a rank, never on an outcome

The entire selection is: *be in the universe on 30 November, and be in the
bottom quintile of calendar-year-to-date return.* Both are knowable on the
formation date. Nothing about what happens afterwards enters it.

**Year-to-date, not trailing twelve months.** This is a mechanism choice and
not a fitted one. The tax year is the calendar year, so the loss a holder can
realise is measured from 31 December to 31 December. A trailing-12-month
ranking would measure something the tax code does not care about.

**A rank, not an absolute threshold.** "Down more than 20%" sounds more
concrete but behaves worse: in 2021 almost nothing qualifies and in 2022
almost everything does, so book size swings with the market rather than with
the mechanism. A quintile cut adjusts automatically and keeps the book
roughly constant, which the minimum-book criterion needs.

**A quintile, not a decile.** The wider cut is the more conservative choice:
it dilutes the effect if one exists, so it biases the read *against* a pass.
A decile would concentrate the signal, and picking the narrower cut because
it concentrates the signal is how a parameter gets fitted before anyone has
looked at anything.

What the rule explicitly does **not** condition on: any return after the
formation date, any fundamental, any news, any filing, delisting status, or
whether the name still exists at exit.

---

## ④ The measurement: an annual book, flat for forty-six weeks

Equal-weighted long book, formed once a year, hedged with IWM. Measured in
calendar time with `qt/calendar_time.py`, the same machinery as spec #3.

```
  30 Nov          15 Dec                        31 Jan
    |               |                              |
    |-- rank YTD -->|======== book is live =======>|
  eligibility     enter                          exit
  fixed here      at close                       at close
```

**🔑 WHEN THE BOOK IS FLAT, THE BENCHMARK IS FLAT.** Outside the window the
strategy holds nothing, and the comparison must therefore be against holding
nothing — excess return is exactly zero on those days, and they are excluded
from the measured series entirely.

This matters more than it looks. If flat days were scored against a live
IWM, the read would be measuring *"six weeks of small caps versus twelve
months of IWM"*, which is mostly a statement about whether IWM went up. That
is a different hypothesis and not the one being declared. Only the ~30
sessions a year when the book is live are measured.

**Turnover is one round trip a year.** The book is bought in December and
sold in January, and nothing is traded in between. At the 50 bp round-trip
assumption that is 50 bp a year of cost, against strategies elsewhere in
this programme that rebalance monthly. This is a genuine structural
advantage of the design and it is why the cost assumption is unlikely to be
what kills it.

---

## ⑤ Pre-registered parameters

Every one of these is fixed before the read. Changing any is a **new
specification** and a different slot.

| | |
|---|---|
| universe | `data/universe/v29_universe_pit.csv` — frozen, point-in-time, ADV $50k–$5M, price ≥ $2 |
| | 152,006 name-months · 3,259 tickers · 2015-09-30 .. 2025-08-31 |
| membership | as of the month-end **on or before** the formation date (i.e. 30 November) |
| ranking metric | total return from the prior 31 December close to the formation close |
| selection | **bottom quintile** of that metric among eligible names |
| entry | first session **on or after 15 December**, at the close |
| exit | first session **on or after 31 January**, at the close |
| cycles | **10**: Dec 2015 → Jan 2016, through Dec 2024 → Jan 2025 |
| weighting | equal, within the book |
| minimum book | **5 names**; below that the cycle is flat and reported, not dropped |
| benchmark / hedge | **IWM**, held only while the book is live |
| flat days | excluded from the measured series; excess is zero by construction |
| round-trip cost | **50 bp**, charged once per cycle on full turnover |
| delisting assumption | **−30%** base case, with sensitivities (see §⑧ criterion 8) |
| survivorship bound | each cycle is charged **phantom positions at −100%**: **2% of that cycle's book, rounded up, never fewer than 3** (see §⑧ criterion 9) |
| standard error | Newey–West, **lag 10**, within cycle |
| reality check | WRC **and** SPA, **`p < 0.0167`** — the V29 panel's family bar (`0.05/3`), not the v27 programme's `0.10/5 = 0.02`. See below. Unread slots charged |
| panel fingerprint | sha256 (CRLF-normalised) `3b48776cc092aa910f31398c0c5355bde4c3641b2959764acbf78d9fa88773f7` — the read must refuse a panel that does not match |
| terminal date | 2027-03-31 (unchanged) |

**Why 0.0167 and not 0.02 — settled by the operator, 2026-11-15.** This
slot belongs to the v27 programme, whose bar is 0.10/5 = 0.02. But it is
measured on `v29_universe_pit.csv`, and two V29 specifications have already
been read against that same panel under a family bar of 0.05/3 = 0.0167. A
third look at one panel is a third comparison on that panel whichever
programme's ledger it is booked to, so it is held to the panel's bar. The
stricter number is used; the choice can only make a pass harder.

The 15 December and 31 January anchors are round calendar dates either side
of the 31 December deadline. They are not tuned, and that claim is checkable
rather than merely asserted: the extractor is written, reviewed and merged
before the read is dispatched, so the git history fixes them in advance.

---

## ⑥ ⚠️ Ten Decembers, not three hundred days

This is the weakness of the specification and it belongs in the open, before
a prior is signed rather than in the discussion of a result.

The measured series will contain roughly 300 daily observations. **They are
not 300 independent observations.** They are ten annual episodes of about
thirty days each, and within an episode the daily returns of an
equal-weighted small-cap book are heavily correlated. The effective sample
size is much closer to **ten** than to three hundred.

Newey–West at lag 10 absorbs part of this. It does not absorb all of it, and
it is applied within cycles — the autocorrelation structure across a
ten-month gap between episodes is not meaningful and is not modelled.

Three consequences, all of which are accepted in advance:

1. **A daily t-statistic will overstate the evidence.** It is reported
   because the rest of the programme reports it and comparability matters,
   but it is not the criterion this specification should be judged on.
2. **The per-year sign test (criterion 5) is doing the real work.** With ten
   cycles, "positive in at least seven" is a statement about consistency
   that a daily t-statistic cannot make.
3. **A pass here is weaker evidence than a pass with the same numbers would
   have been for spec #3.** Spec #3 had 1,025 genuinely separate events.
   This has ten. §⑩ says what that limits.

---

## ⑦ The median criterion, and why the mean is not enough

Spec #2 is the reason this section exists.

```
mean                        +1.19%   ← cleared its bar
median                       -4.49%
positive events                 40%
top 10% (40 of 406 events)  +3,427% summed
mean without that top decile  -8.05%
```

A mean bar passed a strategy in which the typical position lost money and
the average was manufactured by forty lottery tickets. Nothing in that read's
criteria could see it, and the finding only surfaced because a tail analysis
was run afterwards out of suspicion.

So this specification pre-registers **two** median bars, at the two levels
where the failure can hide:

- **Per name** — the median holding-period excess return across every
  position taken across all ten cycles must be positive. This is the bar
  spec #2 would have failed.
- **Per cycle** — the median of the ten annual excess returns must be
  positive. This catches a strategy carried by one extraordinary year.

A mean bar is retained as well, but it is now the weaker of the two. The
intent is explicit: **if the mean and the median disagree, this
specification fails.** That is the lesson of spec #2 written into the
criteria in advance, where it can act, rather than into a post-mortem.

---

## ⑧ The criteria

All nine must clear. Any single miss is a **NOT MET** verdict.

| # | criterion | bar |
|---|---|---|
| 1 | measured sessions | **≥ 250** |
| 2 | book size | **≥ 5 names** on every live session of every counted cycle |
| 3 | annualised excess over IWM, net of cost | **> 0** |
| 4 | Newey–West t on daily excess | **≥ 2.0** |
| 5 | cycles with positive excess | **≥ 7 of 10** |
| 6 | median **per-name** holding-period excess | **> 0** |
| 7 | median **per-cycle** excess | **> 0** |
| 8 | WRC **and** SPA p, at the V29 panel's family bar | **< 0.0167** |
| 9 | criteria **3, 5 and 7 restated with the phantom positions in** | **each still clears** |

Criterion 5 under the null alone is p ≈ 0.17 — it is a **shape**
requirement, not a statistical one, and it is not claimed as evidence by
itself. What it rules out is the failure mode this programme has seen three
times: an effect that lives in two years out of ten and averages well.

**Criterion 8 is evaluated under three delisting assumptions** — the −30%
base case, 0%, and −100% — and the verdict must be unchanged across all
three. A six-week window makes delisting rare, so this sensitivity should be
cheap; if it is not cheap, that is itself the finding and the verdict is NOT
MET.

### Criterion 9 — the survivorship bound, pre-registered 2026-11-15

Criterion 8's delisting sensitivity restates the delistings the book
**observed**. The rehearsal observed none, so on its own it is a test that
cannot fail. Criterion 9 charges for the ones the universe cannot contain.

**The rule.** In every cycle, add phantom positions to the equal-weight
book, each returning **−100%** over the holding period. The number is **2%
of that cycle's book, rounded up, and never fewer than 3**. On the book the
rehearsal built that is 4, 4, 5, 5, 5, 6, 6, 6, 6 and 7 — **54 phantoms
against 2,453 real positions**. A book that was otherwise flat is dragged
about **−2%** per cycle.

**What must hold.** With the phantoms in, the per-cycle excess over IWM is
recomputed, and criteria **3** (annualised excess > 0), **5** (≥ 7 of 10
cycles positive) and **7** (median per-cycle excess > 0) must each still
clear. Criterion 4's Newey–West t is **not** restated: a phantom has no
daily path, and inventing one would be a second assumption stacked on the
first. That is a stated limit of the bound, not an oversight.

**Why 2%, and why it is not tuned.** Across the ten holding windows, 13
unpriceable departures classified as adverse were filed — 0.53% of the
book, and that assumes every one was eligible and in the worst quintile.
The roster is known to be thin before 2023, so the bound is set at roughly
**four times** the observed rate rather than at it. The number was fixed
from a count of filings; no return had been computed for this book when it
was chosen, and none has been since.

**What it does not do.** It does not credit the book for the 17 benign
departures (acquisitions, redemptions) the universe also cannot contain.
The bound is one-sided on purpose: it can only lower a result.

Standing rule, restated because it applies the moment this is declared:
**a read is spent when taken. A bug found afterwards does not reopen it and
does not reset the clock.**

---

## ⑨ What has to happen before this is declared

None of this costs a slot. All of it must precede one.

1. **The extractor and its hermetic validator are written, reviewed and
   merged.** Selection must be provably blind to any post-formation
   outcome — the same `inspect`-based guard spec #4's validator used to
   prove its selection could not see a price.
2. **The availability rehearsal is run and recorded** — count only, no
   return. How many names qualify in each of the ten Decembers, how many
   live sessions each cycle carries, how many positions delist mid-window.
   This is the step that caught spec #4, and it is cheap now that the
   machinery exists.
3. **The event file is fingerprinted** and the sha256 recorded in the
   declaration, so the input cannot move between rehearsal and read.
4. **The prior is signed** by the operator, in a commit that precedes the
   read, with the git timestamp as the evidence.
5. **The reality-check bar is settled.** Done: **0.0167**, the V29 panel's
   family bar, chosen by the operator on 2026-11-15 (§⑤).

Where these stand on 2026-11-15: **1, 2 and 5 are done** (the rehearsal is
run `43671860047`, recorded in §0, and is what produced criterion 9).

**3 is recorded here so it cannot move:** the book built by run
`42977153884` has sha256 (CRLF-normalised)
`52b61b0b4dc8412a0aee5e4ea9521f6e1d8726431bfa350202ffbe058c89a17f`, and the panel it was selected from is fingerprinted in §⑤.
The declaration must repeat both and the read must refuse a mismatch.

**4 is the only thing left, and it is the operator's:** a signed prior,
committed before the read.

On the prior: five of five reads have returned NOT MET, and this is the
most-studied anomaly of the three candidates. A signed prior above the
project's 15% baseline would need an argument this document does not make.

### ✍️ Prior — signed 2026-11-28

> **P(tax-loss selling reversal clears every pre-registered bar in §⑧,
> criteria 1–9) = 10%, signed Southpaw3234, 2026-11-28.**

Recorded before declaration and before any return has been computed for
this book: the only data seen so far is the count-only rehearsal in §⓿ (run
`43671860047`). Below the project's 15% baseline. The number is the
operator's, given in their own words; no argument beyond it is recorded.

The declaration must copy this into the registry as `result.prior` with
`result.prior_signed_at: "2026-11-28"`. ⚠️ **One ordering question for the
declaration:** the input fingerprint above was first written down on
2026-11-15, before this prior. `validate_qt_phase1.test_pre_read_ordering`
requires `prior_signed_at <= inputs_fingerprint.recorded_at`. The
fingerprint must therefore be **re-taken and recorded at declaration**,
dated then, and must equal the hash above (any mismatch means the input
moved and the read is refused). Neither the 11-15 rehearsal nor the
fingerprint computed a return, so the intent of the rule, a prior fixed
before anyone saw how the data behaved, holds. That reasoning is the
operator's to accept at declaration, not this document's to assume.

---

## ⑩ What a pass would and would not establish

**Would:** that within a universe institutions cannot trade at size, names
most exposed to year-end loss realisation were underpriced relative to IWM
in late December and recovered through January, consistently across at least
seven of ten years, after 50 bp of cost, and not as an artifact of searching
five specifications.

**Would not:**

- **That it will persist.** Ten cycles is ten cycles. A constraint-driven
  effect should persist while the constraint does, but the tax code is
  subject to change and the universe's composition is not fixed.
- **That it is tradeable at any size.** The book is several hundred names at
  $50k–$5M ADV. Capacity is a separate question this read does not answer,
  and the 50 bp assumption is a declared parameter rather than a measured
  fill.
- **That the January effect is undiminished generally.** The claim is
  specifically about the illiquid band. A pass here says nothing about
  anywhere else.
- **That the mechanism is tax-loss selling.** The read measures a calendar
  pattern in a ranked subset. Any other December-specific effect that
  correlates with being down on the year would produce the same number. The
  mechanism is the *reason for looking*, not a thing the read establishes.

---

## ⑪ Amendments

### A1 — tickers the price source no longer serves. Approved 2026-11-29.

**Approved by the operator (Southpaw3234), 2026-11-29, before any return was
computed for this specification.** Slot 4 of K=5 is unspent. The rule was
chosen **without fetching or looking at any price** for the names it covers:
the only checks were row counts (does yfinance return any history, yes or no)
and per-cycle counts taken from the declared book alone.

### What happened

| | |
|---|---|
| 2026-11-15 | Availability rehearsal, run `43671860047`: all 1,360 tickers priced |
| 2026-11-29 06:18Z | Read dispatched, run `46232895592`: **refused**, 12 of 1,360 tickers had no price after retries. No return computed, exit 7 |
| 2026-11-29 | Re-dispatched, run `46233886267`: **refused** on the same 12 |

The refusal is `missing_prices` doing what review B3 built it to do: a read
that went ahead would quietly shrink the books.

**The 12 split into two groups** (row counts only, on a local machine,
2026-11-29):

* **10 return no history at all, anywhere:** ACHV, CHAI, DDC, EVFM, EZRA, ITGR,
  KPTI, RAASY, SSTI, TBIO. ITGR returns nothing even for the last 5 days while
  AAPL returns normally, so this is not rate-limiting. yfinance has stopped
  serving these tickers since the rehearsal. Waiting will not bring them back.
* **2 price locally but fail on CI both times:** SNTI, SOS.

**Where they sit** (declared book only):

| cycle | book | affected | names |
|---|---|---|---|
| 2015 | 173 | 3 | ACHV, EVFM, KPTI |
| 2016 | 194 | 4 | ACHV, EVFM, ITGR, KPTI |
| 2017 | 208 | 1 | ACHV |
| 2018 | 210 | 3 | ACHV, EVFM, SOS |
| 2019 | 216 | 2 | ACHV, SSTI |
| 2020 | 263 | 1 | SOS |
| 2021 | 289 | 2 | CHAI, EVFM |
| 2022 | 300 | 7 | CHAI, EVFM, EZRA, RAASY, SNTI, SOS, TBIO |
| 2023 | 289 | 3 | CHAI, KPTI, SNTI |
| 2024 | 311 | 4 | CHAI, DDC, EZRA, SOS |

30 positions out of 2,453 (1.2%). The smallest book is 173 names, so no rule
here can bring a cycle near criterion 2's floor of 5.

### The rule

> **A1. Each of the 12 tickers listed below that has no close at its cycle's
> entry when the read runs is held as a position that stopped trading before
> the first live session. Its sleeve is valued at 1.0 × (1 + delisting
> return) from the first live session to the exit, under the declared
> delisting return: −30% in the base case, and 0% and −100% under criterion
> 8's sensitivities. It counts in the book's size (`n_book`, and so in
> criterion 9's phantom count) and does not count as trading (criterion 2).
> A listed ticker that does price is used at its actual prices, like any
> other name.**
>
> **Any missing ticker NOT on the list still refuses the read (exit 7),
> exactly as now.**
>
> Listed: ACHV, CHAI, DDC, EVFM, EZRA, ITGR, KPTI, RAASY, SNTI, SOS, SSTI, TBIO.

In code, this is the existing death path with `stopped_after = -1`, which
`sleeve_values` already handles (`frozen = 1.0 × (1 + delisting_return)`). No
new arithmetic.

#### Why this rule, and not the alternatives

| option | why not |
|---|---|
| **Drop them** (the current `unpriced_at_entry` path) | They *were* priced at entry: the rehearsal showed it. Dropping names because the free source later deleted them is survivor bias, the defect this spec already charges −30% to correct. It would also shrink the phantom counts. |
| **Charge −100%** | Already one of criterion 8's sensitivities, so it is measured anyway. As the base case it would call ITGR (a company still trading under a ticker yfinance no longer serves) a total loss. |
| **Hold at 0% (flat)** | Also measured anyway, as criterion 8's 0% sensitivity. As the base case it would assume these names did as well as cash, while the spec's declared view is that disappearing small caps lost money. |
| **Wait for paid data** | Possible, but it means paying for data before the 2027-03-31 terminal date. A1 does not rule it out: if those prices arrive before the read, listed names that price are used. |

**A1 is harsher than dropping the names, and harsher than the truth unless
a listed name lost more than 30% in its window.** It applies the base-case
−30% to names that may in fact have survived (ITGR almost certainly did). On
a book of 173–311 names that is roughly 0.3–0.7 percentage points off the
affected cycles' returns. For a listed name that really did lose more than
30% in its window, A1 is kinder than the truth on criteria 3, 5, 6, 7 and 9;
only criterion 8's −100% sensitivity covers that case. That cannot be known
without looking at the prices, which is the point of not looking. The effect
is at most 7 of 300 names in a cycle. *(Wording corrected 2026-11-29 after
the integrity review, N1: the draft said "can only make a pass harder",
which holds in expectation, not in every case.)*

#### The two that price locally

SNTI and SOS are on the list so the read does not depend on whether GitHub's
servers can reach them. If they price on the day, their real prices are used;
if not, A1 applies. The read records which, in `amendment_1.applied_to`.
Fixing the download for these two (for example, a per-ticker fallback when the
batch call fails) would change the read's code. It is **not** part of this
amendment, and would need its own reviewed commit.

### What changes

**Registry**, `data/registry/specifications.json`, under `tax_loss_reversal_v1`:

```json
"amendments": [{
  "id": "A1",
  "recorded_at": "2026-11-29",
  "recorded_at_utc": "<UTC time of the commit>",
  "no_history_tickers": ["ACHV","CHAI","DDC","EVFM","EZRA","ITGR",
                         "KPTI","RAASY","SNTI","SOS","SSTI","TBIO"],
  "treatment": "held as stopped before the first live session; declared delisting return applied (-0.30 base; 0.0 and -1.0 under criterion 8)",
  "chosen_without_prices": true,
  "refused_attempts": ["46232895592", "46233886267"]
}]
```

The book and panel are **unchanged**, so their fingerprints stay the same. The
prior (10%, signed 2026-11-28) is **unchanged**. The operator may re-sign it
if they judge that A1 changes the question; it is the same question with a
harder charge on 30 positions.

**`run_tax_loss_read.py`**

* Read `no_history_tickers` from the registry, never from a constant in the
  script, so the list is fixed in the record and not in editable code.
* `missing_prices` refuses only tickers that are missing **and not** listed.
* `measure_cycles`: a listed ticker with no close at entry gets
  `{"rel": ones, "stopped_after": -1, "exit_is_print": False}` instead of
  going to `unpriced_at_entry`.
* The result records `amendment_1: {applied_to: [...], priced: [...]}`.

**`validate_tax_loss_read.py`**: checks to add, each inverted to prove it is
wired:

* A listed, unpriced ticker is valued at exactly 0.70 / 1.00 / 0.00 under the
  three delisting returns, from the first live session.
* It counts in `n_book` and not in `min_trading_names`.
* A listed ticker that **does** price uses its prices.
* An **unlisted** missing ticker still refuses (exit 7).
* The list comes from the registry, structurally (AST): no ticker literal in
  the script.
* Ordering: `prior_signed_at <= inputs_recorded_at <= amendments[*].recorded_at <= read_at`.

**Spec document**, `docs/V27_SPEC4_TAX_LOSS_REVERSAL.md`: this section, §⑪ recording A1, the two refused runs and this reasoning.

### Order of commits (rebase-merge, one commit per step)

1. This section, §⑪ (approved 2026-11-29)
2. Registry: the `amendments` entry
3. Code and validator, then `integrity-reviewer` on the diff
4. `mode=check` dispatched from master; then the operator decides on the read

### What this amendment does not do

* It does not change the book, the panel, the benchmark, any threshold, the
  cost, the terminal date or the prior.
* It does not reopen anything. Under CLAUDE.md §3.3 a refused download is not
  a read, and no outcome has been seen.
* It does not make the data survivor-free. It stops the free source's
  deletions from making the book *more* survivor-biased than it was on the
  date it was declared.

### Integrity review, 2026-11-29

No blocking findings. Fixed before merge: S1 (`priced_at_entry` counted A1's
unpriced names as priced), S2 (A1's names were counted as stopping *in* the
window; now `n_a1_charged_at_entry`, and the result's field is
`amendment_1.applied_to` as promised above), S3 (the registry, which now
changes the computation, is in the committed-code check and its sha256 in
the provenance), N1 (wording above), N2 (`read_at` is a UTC day), N3
(per-session and argument-identity checks), N4 (a duplicate A1 entry refuses).

**Recorded, not fixed (outside this change):** `Referee.save()`
(`qt/referee.py`) writes only its own dataclass fields. Called on the real
registry it would erase `amendments` and `inputs_fingerprint`, after which
the amendment ordering check would skip silently. Nothing calls it on the
real registry today (recording a read is the operator's commit), and
`validate_tax_loss_read::a1-list-read-from-the-registry` would go red if it
happened.

---

## ⑫ The read, 2026-11-29: NOT MET

Run `46241047258`, dispatched from master at `063b81a`, 2026-11-29T08:06Z,
under amendment A1. **Read 4 of 5. Spent.** The result and the price snapshot
it used are committed as `data/events/tax_loss_read_v1.json` and
`data/events/tax_loss_read_v1_prices.csv`, with their sha256 in the registry.
A1 applied to all 12 listed tickers: 30 positions charged as stopped before
the first live session. Every other ticker priced.

| | criterion | measured | bar |
|---|---|---|---|
| ✅ | 1 measured sessions | 304 | ≥ 250 |
| ✅ | 2 fewest names trading | 170 | ≥ 5 |
| ✅ | 3 annualised excess, net | +0.8342 | > 0 |
| ❌ | **4 Newey-West t, lag 10 within cycle** | **1.80** | ≥ 2.0 |
| ✅ | 5 positive cycles | 8 of 10 | ≥ 7 |
| ❌ | **6 median per-name excess** | **−0.0112** | > 0 |
| ✅ | 7 median per-cycle excess | +0.0688 | > 0 |
| ❌ | **8 WRC / SPA p (−30% / 0% / −100%)** | **0.031 / 0.0225 / 0.047** | < 0.0167 under all three |
| ✅ | 9 with 54 phantoms | +0.5242 ann., 7 of 10, median +0.0446 | |
| ❌ | **mean / median rule** | per name +0.0863 / −0.0112 | same sign |

**What it says.** The book made money on average and in most years, but
the typical name did not beat IWM: a minority of large winners carries the
mean, which is the shape §⑦ and the mean/median rule were declared to catch.
After counting the search, it is not distinguishable from chance. The
verdict does not turn on A1: under the 0% assumption, where A1's names are
flat rather than −30%, criterion 8 still misses, and criterion 4 misses
independently. The 2020 cycle (+34.8% excess) is about four times any other;
it is recorded as measured, and nothing is excluded after the fact. The
+83% annualised figure annualises six-week holds and is not a return anyone
would earn. The universe is survivors, which flatters the book, and it still
missed.

**Anti-deferral.** This read is spent. No bug found afterwards reopens it,
and no bar moves. Under CLAUDE.md §0 the programme stays closed; this read
does not change that. K: 4 of 5 spent, 1 remaining, terminal 2027-03-31.
