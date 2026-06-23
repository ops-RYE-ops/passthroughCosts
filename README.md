# PPA Non-Commodity Cost Modeller

Understand non-commodity costs for sleeved, baseline PPA agreements — to pick the most
cost-effective intra-PPA tariff (full passthrough / fixed / two-rate / tri-rate), project
client costs, and see which clients suit which structure.

Now driven by the **2026/27 LC14 Statement of Charges**: real DUoS rates and band windows,
matched to each site by its **LLFC / DUoS Tariff ID** — so the "which tariff class" decision
lives on the meter (in `sites.csv`), not hardcoded in the model.

## Files

| File | What it is | You edit? |
|------|-----------|-----------|
| `sites.csv` | **Your site register.** One row per site: `site_id, organisation, site_name, postcode, dno_id, llfc, agreed_capacity_kVA, gsp_group`. | **Yes** |
| `dno_rates.py` | Band windows (authoritative, from the statement), GB-wide charges, commodity block. | Yes — for GB rates & commodity |
| `duos_tariffs.csv` | Every DNO tariff row, extracted verbatim from the statement, keyed by DNO + LLFC. | No — regenerate via extractor |
| `extract_duos_tariffs.py` | Rebuilds `duos_tariffs.csv` from a statement workbook. | Run when rates change |
| `ppa_modeller.py` | The engine. | No |
| `hh_data/` | Drop HH CSV exports here. | Add files |
| `output/` | Generated each run. | No |

## Run

```bash
python ppa_modeller.py
```

1. Add each site to `sites.csv` with its DNO id (MPAN distributor id, e.g. London = 12),
   its LLFC, and agreed capacity in kVA.
2. Drop the site's HH export in `hh_data/` named `<site_id>.csv` (columns `timestamp`, `load`).
3. Run. Outputs land in `output/`:
   - `<site>_detail.csv` — every half-hour with band & DUoS cost
   - `<site>_summary.csv` — full component breakdown
   - `portfolio_comparison.csv` — all sites × the four tariff structures + a suggested structure

## HH data formats & auto-conversion

The engine works in **long** format (one row per half-hour: `timestamp`, `load`). Supplier
exports are often **wide** (one row per day, 48 period-ending columns, sometimes plus 48
data-quality "Flag" columns). `hh_loader.py` is the single source of truth for detecting and
converting formats:

- **In the app:** just upload — the uploader accepts `.csv` and `.xlsx`, detects the format,
  converts wide→long in memory, and shows an *Upload status* panel (detected format, days,
  total kWh, plus warnings for fully-zero days and missing Nov–Feb CM coverage). A supplier
  file containing multiple meters is split into one site per meter automatically.
- **On the command line (batch):** `python convert_supplier_hh.py "<file>.xlsx" --out hh_data`
  writes `<meter_id>.csv` ready for the script workflow. Same conversion logic as the app.
- **Unknown layouts fail safely** — a clear error, never a silent mis-read. Add new supplier
  formats in `hh_loader.py`.

## Organisations

Each site carries an `organisation` so a multi-client register can't get muddled — the org
is the leading column in the portfolio output and labels every per-site result. In the
Streamlit app, when more than one organisation is present a filter appears to narrow the
view to selected clients. (Sites are still keyed uniquely by `site_id`/MPAN, so org is for
human readability and grouping, not matching.)

## How sites map to rates (the key design point)

You raised the right concern: there's no one-size-fits-all tariff class. The model solves
this without exploding in complexity by letting the **LLFC do the work**:

- Each DNO sheet has ~30+ tariff rows. The extractor pulls them all into `duos_tariffs.csv`,
  one row per `(DNO, LLFC)`, with red/amber/green units, fixed (p/MPAN/day), capacity
  (p/kVA/day), exceeded-capacity and reactive charges — **taken verbatim** from the cells.
- You declare each site's LLFC once in `sites.csv`. The engine looks up the exact tariff row.
- No tariff-class judgement is baked into code. The LLFC *is* the decision, and it's a
  property of the meter (on the supplier flows / HH header).

If a site's `(DNO, LLFC)` isn't found, the engine **warns and reports DUoS as NaN** — it
never guesses.

## What's modelled

**DUoS** — red/amber/green unit charges (p/kWh) by band; fixed charge (p/MPAN/day); capacity
charge (p/kVA/day) × agreed kVA.

**Flat levies** — RO, CfD, FiT, AAHEDC (2026/27 AAHEDC = 0.0442 p/kWh). Simple p/kWh on all units.

**BSUoS** — *seasonal* volumetric, applied per-half-hour by month then blended:
summer (Apr–Sep) and winter (Oct–Mar) rates set separately (2026/27 final-draft: 1.42 /
1.19 p/kWh). Not a single flat number.

**Capacity Market** — *not* a flat rate. Computed as
`peak_consumption_MWh × WAF × levy_rate_£/MWh`, where peak = HH consumption on **weekdays
16:00–19:00, 1 Nov – end Feb**. The engine sums that window directly from the HH data, so
it's exact. The levy rate is supplier-quoted (set per run); WAF defaults to 1.01. Reported
as both £ and equivalent p/kWh. **If the HH data doesn't span Nov–Feb, the engine warns that
CM will understate** — use a full year of data for an accurate CM figure.

**TNUoS** — location-specific (not GB-wide), two parts, both from the LC14 TNUoS workbook
(extracted by `extract_tnuos.py` into three CSVs):

- *Residual* (£/site/annum) — the site's TCR band is **auto-derived from its DUoS tariff
  name** via the statement's mapping tab, so no manual band entry. "Non-Final Demand"
  tariffs (e.g. "LV Site Specific No Residual") correctly pay **£0** residual.
- *Locational* (£/kW × agreed kW) — keyed by **transmission zone (1–14)**. The site's zone is
  resolved from its **GSP group** (the `gsp_group` column in `sites.csv`) via
  `tnuos_gsp_zone.csv`. **Important:** the TNUoS charges file and Elexon's Zones-to-GSP file
  use *different* zone numberings (Elexon Zone 3 = London; TNUoS charge Zone 12 = London), so
  `extract_tnuos.py` builds the GSP→zone map by matching **region name**, not zone number.
  All 14 groups matched cleanly. Sites whose GSP isn't in the map have locational **excluded
  with a warning, never guessed**.

Agreed capacity is treated as **kW directly** (no kVA→kW conversion).

To (re)build all TNUoS tables including the GSP→zone map:

```bash
python extract_tnuos.py "2026_27 TNUoS charges (LC14).xlsx" "Zones to GSP Groups.csv"
```

**Commodity baseload** — the PPA wholesale block.

Fixed charges are annualised and expressed as equivalent p/kWh on the EAC so they compare
like-for-like with volumetric components. All rates can be overridden per-run from the
Streamlit sidebar. Each site result includes a **cost-stack breakdown** — every component
in p/kWh and £/year, summing to the bottom-line unit rate, with plain-English notes.

### How often each rate changes (update cadence)

| Component | Cadence | Notes |
|-----------|---------|-------|
| DUoS (unit/fixed/capacity) | **Annual**, from 1 April | Re-run `extract_duos_tariffs.py` on the new LC14 statement each charging year. |
| TNUoS (locational + residual) | **Annual**, from 1 April | Re-run `extract_tnuos.py`. |
| RO / CfD / FiT / AAHEDC | **Annual** (per delivery year) | Fixed for the charging year once published; update in `dno_rates.py`. |
| BSUoS | **Seasonal** (summer/winter) | Fixed forecast £/MWh since the Apr-2023 reform; two values per year. |
| Capacity Market levy | **Per delivery year**, supplier-quoted | Default is an **estimate** (~£50/MWh, basis: 2026/27 T-4 £63/kW + T-1 £5/kW auctions). Override with the client's quote. |
| Commodity baseload | **Per deal** | Your PPA wholesale block — set per run. |

So the flat levies (RO/CfD/FiT/AAHEDC) stay fixed through the rest of 2026/27 until the
next April refresh; BSUoS only switches between its summer and winter value; CM is the one
to confirm against the supplier quote per client.

## Band windows — authoritative, and they corrected the CSV

Windows in `dno_rates.py` are transcribed from the statement and **supersede** the earlier
`dno_rules.csv`. Notable corrections the statement revealed:

- **London (12):** split Red — 11:00–14:00 *and* 16:00–19:00 (CSV had only 16–19).
- **North Scotland (17):** single weekday Red 16:00–19:00 (CSV's midday peak was wrong),
  plus weekend Amber 12:00–20:00.
- **Southern (20):** weekend Amber 09:30–21:30 (CSV had none).
- **North West (16):** weekend Amber 16:00–19:00 (CSV had 16:30–18:30).
- All statements say "Monday to Friday **including Bank Holidays**" → bank holidays are
  charged as weekdays.

South Wales (21) is intentionally excluded — no customers there.

## The four tariff structures

All four recover the **same total non-commodity cost** on the analysed profile (verified to
the penny). The spread of rates shows shape exposure: **tri-rate/passthrough** for peaky
sites that can shift demand; **two-rate** for an off-peak skew; **fixed** for flat, low-risk
profiles. `portfolio_comparison.csv` adds a `suggested` heuristic — tune the thresholds in
`suitability_hint()` to your commercial appetite.

## Updating rates next year

Drop the new statement workbook in and run:

```bash
python extract_duos_tariffs.py "<new statement>.xlsx"
```

This regenerates `duos_tariffs.csv` and dumps each DNO's time-band text to
`band_blocks_dump.txt` so you can eyeball and update the windows in `dno_rates.py` if a
DNO changes its bands. Then update the GB component rates and commodity block for the new
delivery year.

## Known simplifications / next steps

- **TNUoS is fully live** — residual auto-derived from the DUoS tariff, locational from the
  GSP→zone map. Both reconcile to source values.
- **CM accuracy** depends on a full year of HH data (to observe the Nov–Feb peak window).
  The engine warns when data is incomplete.
- **Seasonal bands:** DUoS band windows are modelled year-round; if any DNO splits winter/
  summer bands, the window structure supports adding a season key.
- **Exceeded-capacity & reactive-power charges** are extracted into `duos_tariffs.csv` but
  not yet costed (they need excess-kVA and kVArh data).
