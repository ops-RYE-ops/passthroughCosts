# RYE PPA Modeller — Costing Methodology

**Purpose of the modeller:** compute the *true passthrough cost* of electricity per site,
independently, so we can lay it next to a supplier's fixed quote and see exactly what the
supplier is adding. The whole value of the tool depends on that independence — the moment a
cost in our model is calibrated *to* a supplier's quote, we can no longer detect that
supplier's markup on it.

This document defines what belongs in the true-cost model, what does not, and where every
number comes from. It is the reference the engine and its rate files must follow.

---

## The golden rule

> **Every number in the true-cost model comes from the published regulatory rulebook —
> never from a supplier's quote.** A supplier quote is only ever *corroboration*.

Matching a supplier on a regulated charge is not circular: it just means we and they read the
same NESO / Ofgem / EMRS / DNO statement. The proof this works is TNUoS — we sourced the
residual from NESO, landed ~30% *below* Octopus's 36-month charge, and that gap is precisely
the term-escalation and markup we are trying to expose. Had we calibrated TNUoS *to* Octopus,
that gap would have disappeared and we'd have blinded ourselves.

---

## Two buckets

Every line on a supplier quote falls into one of two buckets.

### Bucket A — True passthrough cost (regulated; stays in the model)

Regulated or published charges that *every* supplier passes through at cost. We source each
from its primary statement and compute it from the client's own load profile. These are the
model's job.

### Bucket B — Supplier services & margin (excluded; this is the markup we measure)

Costs that exist only because a supplier is standing between the client and the market —
their services, their risk transfer, and their profit. On a genuine passthrough contract the
client bears the underlying reality directly (actual wholesale shape, actual imbalance), so
there is no fixed "fee". A supplier's fixed fee for these is *their* price, margin included.
These must **not** enter the true-cost number; they live in the comparison layer as the thing
we are exposing.

---

## Component-by-component

| Component | Bucket | Priced at | Source of truth | Notes |
|---|---|---|---|---|
| DUoS (unit / fixed / capacity) | A — true cost | Site | DNO LC14 charging statements → `duos_tariffs.csv` by (DNO, LLFC) | Red/Amber/Green split computed from the site's HH profile |
| TNUoS residual | A — true cost | Site (+ term overlay) | NESO Final TNUoS Tariffs (TCR banded demand residual, £/site/**day** × 365) | Band derived from the DUoS tariff; see term overlay below |
| TNUoS locational | A — true cost | Site | NESO locational £/kW by zone, on agreed capacity + GSP zone | £0 in some zones (correct, not a gap) |
| Policy levies — RO, CfD, FiT, EII, BICS, Elexon/BSC, Nuclear RAB, AAHEDC | A — true cost | National flat | Ofgem / GOV.UK / scheme administrators | 5.514 p/kWh total for 2026/27; passed through at cost |
| BSUoS | A — true cost | National (seasonal) | **NESO published BSUoS tariff** | Source from NESO, *not* from the quote |
| Capacity Market | A — true cost | Site (peak-driven) | **EMRS published CM cost ÷ GB peak demand** | Levy £/MWh derived from EMRS; mechanic = peak-window MWh × levy |
| Losses | A — true cost | Site | Regulated Line Loss Factors (LLFs) on wholesale | Compute a loss-adjusted gross-up (~11%), don't hardcode a flat fee |
| Wholesale / baseload | A — true cost | Market | Forward curve for the term | The commodity block |
| **Shaping fee** | **B — supplier** | (client fee) | — | Cost of shaping baseload to profile *plus supplier risk premium*. Excluded from true cost. |
| **Imbalance fee** | **B — supplier** | (fee) | — | Passthrough client bears actual cash-out; a fixed fee is the supplier's risk transfer. Excluded. |
| **Management fee** | **B — supplier** | (fee) | — | Pure supplier margin. Excluded. |
| **Any uplift on a regulated charge** | **B — supplier** | — | — | e.g. a supplier charging above the published TNUoS/CM. This *is* the markup. |

---

## The two corrections this locks in

Two numbers proposed during the Mission Mars reconciliation drifted toward the supplier's
figures and are corrected here:

1. **Capacity Market must be derived from EMRS, not backed out of Octopus.** Backing the
   levy out of Octopus's CM charge (~£380/MWh implied) would import whatever margin Octopus
   embeds. Instead: take EMRS's published CM cost for the delivery year ÷ GB peak-window
   demand to get the levy £/MWh independently, then apply our peak-window mechanic. Compare
   the result to Octopus's implied ~£380 — any excess is *their* markup, now visible instead
   of hidden.

2. **BSUoS must come from NESO's published tariff, not the quote's ~1.56p.**

And, restating the bucket rule for the ones most easily confused: **shaping and imbalance are
not added to true cost.** They are supplier services and sit in Bucket B.

---

## TNUoS term-escalation overlay

The true-cost model computes the **year-1 (2026/27)** regulated cost. A supplier's *fixed*
multi-year quote prices the *rising* regulated charge forward and holds it, so a like-for-like
comparison needs a term overlay — not a bigger residual.

Measured directly from the Octopus quotes (TNUoS standing as a multiple of our year-1 figure,
identical across all four Mission Mars sites):

| Term | Multiple of year-1 |
|---|---|
| Spot / year-1 | 1.00× |
| 12 months | 1.12× |
| 24 / 36 / 60 months | 1.30× |

The plateau from 24 months onward matches the quote's own footnote that non-energy is fixed
for the first two years then reverts to passthrough. Capacity Market escalates the same way.
The overlay is a **comparison feature**, applied on top of the year-1 true cost — it never
changes the underlying regulated rate.

---

## What the comparison exposes

With the buckets clean, the difference between our true cost and a supplier's fixed quote
breaks down into three legible parts:

```
Supplier fixed quote
  − True passthrough cost (Bucket A, year-1)
  = Term-escalation premium        (forward-pricing the rising regulated stack)
  + Supplier services              (shaping + imbalance)
  + Margin                         (management fee + any uplift on regulated charges)
```

That breakdown *is* the RYE pitch: transparent true cost, a flat SaaS fee, and a clear view
of the margin embedded in a commission-based or fixed supplier offer.

---

## Evidence base

Established from five real Octopus PPA quotes (Mission Mars, Big Mamma, White Rabbit, X&Y,
Treetop — 34 meters), cross-checked against NESO's published 2026/27 tariffs:

- **TNUoS residual basis verified.** NESO levies the TCR demand residual per meter *per day*;
  their published HV3 figure (£67,677/yr for 2026/27) matches our corrected table exactly.
  This confirmed the ×365 fix.
- **Losses are globally flat** at 0.8611 p/kWh across every meter of every client — a uniform
  gross-up, not an attributed cost.
- **Imbalance is effectively flat** (0.2143–0.2159) — a fixed fee with sub-1% client variation.
- **Shaping is client-level, not site-level** — constant within each client, different between
  them (Mission Mars 0.458, Big Mamma 0.497, White Rabbit 0.629, X&Y 0.699, Treetop 0.711),
  confirming it is priced once on the whole portfolio's load shape. It is a supplier service.
- **Capacity Market is site/profile-driven** (1.21–2.36 p/kWh); the off-peak-skewed Manchester
  site carries the lowest CM rate, confirming our peak-window mechanic is structurally right
  and only the levy rate was wrong.
- **TNUoS and CM both escalate by term then fix at the 2-year level**, per the table above.

---

## Status

| Item | State |
|---|---|
| TNUoS residual × 365 (CSV + extractor) | ✅ Done, validated to NESO |
| Policy levy recalibration (5.514 p/kWh) | ✅ Done, sourced from published rates |
| Losses via LLFs | ⬜ To build (currently absent) |
| BSUoS from NESO published tariff | ⬜ To source/set |
| Capacity Market levy from EMRS | ⬜ To derive (replaces £50 estimate; not the Octopus back-out) |
| TNUoS term-escalation overlay | ⬜ To build (comparison layer) |
| Shaping / imbalance / management | ➖ Deliberately excluded from true cost (Bucket B) |

_Last updated: July 2026. Maintain the Bucket A sources when annual statements refresh._
