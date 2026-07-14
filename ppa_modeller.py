"""
ppa_modeller.py  —  PPA NON-COMMODITY COST ENGINE
================================================================
Repeatable modeller for sleeved baseline PPA non-commodity costs.
Now LLFC-driven: each site's DUoS tariff is looked up by its (DNO, LLFC)
from duos_tariffs.csv, so there is no "which tariff class" judgement in code.

INPUTS
  hh_data/<site_id>.csv   HH exports. Columns: timestamp, load (kWh/HH).
  sites.csv               site register: site_id, dno_id, llfc,
                          agreed_capacity_kVA  (see template).
  duos_tariffs.csv        DUoS rates extracted from the LC14 statement
                          (run extract_duos_tariffs.py to (re)build it).
  dno_rates.py            band windows, GB components, commodity block.

RUN
  python ppa_modeller.py

OUTPUTS  (output/)
  <site>_detail.csv         per-HH band & DUoS cost
  <site>_summary.csv        full component breakdown for the site
  portfolio_comparison.csv  all sites x 4 tariff structures + suggestion

COSTS MODELLED
  DUoS  : red/amber/green unit (p/kWh) by band   [volumetric]
        + fixed charge (p/MPAN/day)               [fixed]
        + capacity charge (p/kVA/day) x agreed kVA [fixed]
  GB    : RO/CfD/FiT/BSUoS/CM/AAHEDC (volumetric) + TNUoS (fixed)
  Commodity baseload (p/kWh)
Fixed charges are annualised and expressed as equiv p/kWh on the EAC so
they compare like-for-like with volumetric components.

NEVER invents a rate: any missing rate/LLFC -> warning + NaN. Sites on an
Independent DNO (IDNO) are flagged BY NAME so their data can be sourced.
================================================================
"""

import os
import re
import glob
import csv
import datetime as dt
import pandas as pd
import numpy as np

import dno_rates as R

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HH_DIR = os.path.join(BASE_DIR, "hh_data")
OUT_DIR = os.path.join(BASE_DIR, "output")


# ----------------------------------------------------------------------
# England & Wales + Scotland bank holidays (statements treat these as
# weekdays). Extend this set each year as needed. 2026 listed; add 2027+.
# ----------------------------------------------------------------------
BANK_HOLIDAYS = set()  # e.g. {dt.date(2026,1,1), ...}. Empty = treat all
# weekdays normally. Bank holidays are charged AS weekdays per the
# statement wording, so leaving this empty is already correct for banding;
# it exists only if you later want to flag/handle them differently.


def _warn(msg):
    print(f"  ⚠️  {msg}")


def _norm_llfc(v):
    """Normalise an LLFC to a clean string for matching. Strips a trailing '.0'
    from numeric cells ('70.0'->'70') AND leading zeros from purely-numeric
    LLFCs ('072'->'72'), so a register LLFC still matches the rate table when
    Excel dropped the leading zero as the statement was extracted (register
    '072' vs table '72'). Alphanumeric codes ('N01', 'C2G') are left untouched
    (never mangles codes — the old rstrip('.0') bug turned '70' into '7')."""
    s = str(v).strip()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    if s.isdigit():
        s = str(int(s))   # '072'->'72', '001'->'1'; both sides normalise equally
    return s


# ----------------------------------------------------------------------
# Load reference data
# ----------------------------------------------------------------------
def load_sites():
    path = os.path.join(BASE_DIR, R.SITES_CSV)
    sites = {}
    if not os.path.exists(path):
        _warn(f"{R.SITES_CSV} not found — no site metadata. Create it from the template.")
        return sites
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            sid = str(row["site_id"]).strip()
            sites[sid] = {
                "organisation": str(row.get("organisation", "") or "").strip(),
                "site_name": row.get("site_name", "").strip(),
                "postcode": str(row.get("postcode", "")).strip().upper(),
                "dno_id": str(row.get("dno_id", "")).strip(),
                "llfc": _norm_llfc(row.get("llfc", "")),
                "agreed_capacity_kVA": _to_float(row.get("agreed_capacity_kVA")),
                "gsp_group": str(row.get("gsp_group", "") or "").strip(),
            }
    return sites


def load_duos_tariffs():
    """Return {(dno_id, llfc): {rates...}} from duos_tariffs.csv."""
    path = os.path.join(BASE_DIR, R.DUOS_TARIFFS_CSV)
    table = {}
    if not os.path.exists(path):
        _warn(f"{R.DUOS_TARIFFS_CSV} not found — run extract_duos_tariffs.py first.")
        return table
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            key = (str(row["dno_id"]).strip(), _norm_llfc(row["llfc"]))
            table[key] = {
                "tariff_name": row.get("tariff_name", ""),
                "Red": _to_float(row.get("red_p_kwh")),
                "Amber": _to_float(row.get("amber_p_kwh")),
                "Green": _to_float(row.get("green_p_kwh")),
                "fixed_p_day": _to_float(row.get("fixed_p_mpan_day")),
                "capacity_p_kva_day": _to_float(row.get("capacity_p_kva_day")),
            }
    return table


def _to_float(v):
    if v is None:
        return np.nan
    s = str(v).strip()
    if s == "":
        return np.nan
    try:
        return float(s)
    except ValueError:
        return np.nan


# ----------------------------------------------------------------------
# IDNO LLFC map (optional) — lets an IDNO flag name the tariff class + host
# GSP resolved from the meter's LLFC, so you know exactly what to source.
# ----------------------------------------------------------------------
_IDNO_MAP_CACHE = None


def load_idno_map():
    """Return {(idno_id, llfc): {'band', 'gsp'}} from IDNO_LLFC_MAP_CSV, or {}
    if the file is absent. Never guesses — absent file = no extra detail."""
    global _IDNO_MAP_CACHE
    if _IDNO_MAP_CACHE is not None:
        return _IDNO_MAP_CACHE
    table = {}
    path = os.path.join(BASE_DIR, getattr(R, "IDNO_LLFC_MAP_CSV", "idno_llfc_map.csv"))
    if os.path.exists(path):
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                key = (str(row.get("idno_id", "")).strip(), _norm_llfc(row.get("llfc", "")))
                table[key] = {"band": str(row.get("band", "")).strip(),
                              "gsp": str(row.get("gsp", "")).strip()}
    _IDNO_MAP_CACHE = table
    return table


def _idno_llfc_hint(dno_id, llfc):
    """A short '(LLFC X = <tariff class>; host GSP Y)' string if the IDNO map
    resolves this meter's LLFC; empty string otherwise."""
    info = load_idno_map().get((str(dno_id).strip(), _norm_llfc(llfc)))
    if not info:
        return ""
    bits = []
    if info.get("band"):
        bits.append(f"LLFC {llfc} = {info['band']}")
    if info.get("gsp"):
        bits.append(f"host GSP {info['gsp']}")
    return (" (" + "; ".join(bits) + ")") if bits else ""


# ----------------------------------------------------------------------
# IDNO -> host DNO resolution (Relative Price Control pass-through)
# An IDNO meter is priced on its HOST DNO's bands + tariff row: the host is
# resolved from the site's GSP group, and the host tariff row is matched by
# TARIFF CLASS (the IDNO's LLFC won't be a key in the host's rows, so we map
# LLFC -> class via the IDNO LLFC map, then class -> host row by a normalised
# class key). Assumes IDNO rates == host rates (conservative upper bound).
# ----------------------------------------------------------------------
def _norm_gsp(v):
    s = str(v or "").strip().upper()
    if not s:
        return ""
    return s if s.startswith("_") else "_" + s


def _tariff_class_key(name):
    """Canonical key for a DUoS tariff class, robust to wording differences
    between the host statement ('LV Site Specific Band 1', 'Non-Domestic
    Aggregated or CT Band 1') and the IDNO LLFC map ('LV site specific band 1',
    'Non domestic aggregated Band 1'). Returns e.g. 'lv ss b1', 'lvsub ss b0'."""
    s = re.sub(r"[^a-z0-9]+", " ", str(name).lower()).strip()
    toks = set(s.split())
    parts = []
    if "sub" in toks and "lv" in toks:
        parts.append("lvsub")
    elif "hv" in toks:
        parts.append("hv")
    elif "lv" in toks:
        parts.append("lv")
    if "site" in toks and "specific" in toks:
        parts.append("ss")
    elif "aggregated" in toks or "aggregate" in toks:
        parts.append("agg")
    if "generation" in toks:
        parts.append("gen")
    if "domestic" in toks and "non" not in toks:
        parts.append("dom")
    if "unmetered" in toks:
        parts.append("ums")
    m = re.search(r"band\s*([1-4])", s)
    if m:
        parts.append("b" + m.group(1))
    elif ("no" in toks and ("residual" in toks or "rp" in toks)):
        parts.append("b0")
    elif "with" in toks and "residual" in toks:
        parts.append("br")
    return " ".join(parts)


_HOST_CLASS_INDEX = None


def _host_class_index(tariffs):
    """Build {(dno_id, class_key): tariff} so an IDNO class can be priced on the
    host DNO's equivalent row by class, not by LLFC. Cached per tariffs table."""
    global _HOST_CLASS_INDEX
    if _HOST_CLASS_INDEX is not None:
        return _HOST_CLASS_INDEX
    idx = {}
    for (dno_id, _llfc), t in tariffs.items():
        key = _tariff_class_key(t.get("tariff_name", ""))
        if key:
            idx.setdefault((dno_id, key), t)  # first row per class wins
    _HOST_CLASS_INDEX = idx
    return idx


def _resolve_idno_tariff(idno_id, llfc, host_dno, tariffs):
    """Return the host DNO tariff row for an IDNO meter, matched by class via
    the IDNO LLFC map. None if the LLFC isn't mapped or the class isn't on the
    host — the caller then warns rather than guessing."""
    info = load_idno_map().get((str(idno_id).strip(), _norm_llfc(llfc)))
    if not info or not info.get("band"):
        return None
    key = _tariff_class_key(info["band"])
    return _host_class_index(tariffs).get((host_dno, key)) if key else None


_TNUOS_CACHE = None


def load_tnuos():
    """Load and cache the three TNUoS tables. Returns a dict with:
       locational: {zone:int -> £/kW}, residual: {TCR band -> £/annum},
       band_map: {duos_tariff_name -> {'tcr_band','non_final'}}.
    Returns None if TNUoS disabled or files missing."""
    global _TNUOS_CACHE
    if _TNUOS_CACHE is not None:
        return _TNUOS_CACHE
    cfg = R.TNUOS_CONFIG
    if not cfg.get("enabled"):
        return None
    loc, res, bmap = {}, {}, {}
    try:
        with open(os.path.join(BASE_DIR, cfg["locational_csv"]), newline="") as f:
            for row in csv.DictReader(f):
                loc[int(float(row["zone"]))] = _to_float(row["hh_demand_gbp_per_kw"])
        with open(os.path.join(BASE_DIR, cfg["residual_csv"]), newline="") as f:
            for row in csv.DictReader(f):
                res[str(row["tcr_band"]).strip().upper()] = _to_float(row["gbp_per_site_per_annum"])
        with open(os.path.join(BASE_DIR, cfg["band_map_csv"]), newline="") as f:
            for row in csv.DictReader(f):
                bmap[str(row["duos_tariff_name"]).strip()] = {
                    "tcr_band": str(row.get("tcr_band", "")).strip().upper(),
                    "non_final": str(row.get("non_final_demand", "")).strip().lower() == "true",
                }
    except FileNotFoundError as e:
        _warn(f"TNUoS file missing ({e.filename}) — TNUoS excluded. Run extract_tnuos.py.")
        return None
    # GSP group -> zone (optional; locational excluded if absent)
    gsp_zone = {}
    gz_path = os.path.join(BASE_DIR, cfg.get("gsp_zone_csv", ""))
    if os.path.exists(gz_path):
        with open(gz_path, newline="") as f:
            for row in csv.DictReader(f):
                gsp_zone[str(row["gsp_group"]).strip()] = int(float(row["tnuos_zone"]))
    else:
        _warn("tnuos_gsp_zone.csv not found — TNUoS locational excluded until built "
              "(run extract_tnuos.py with the Elexon Zones-to-GSP file).")
    _TNUOS_CACHE = {"locational": loc, "residual": res, "band_map": bmap,
                    "gsp_zone": gsp_zone}
    return _TNUOS_CACHE


# ----------------------------------------------------------------------
# Banding
# ----------------------------------------------------------------------
def assign_bands(df, band_windows):
    df["DUoS_Band"] = "Green"
    is_weekday = df["weekday"] < 5
    for day_type, base in (("weekday", is_weekday), ("weekend", ~is_weekday)):
        windows = band_windows.get(day_type, {})
        for band in ("Amber", "Red"):   # Amber first so Red overrides overlaps
            for (start, end) in windows.get(band, []):
                m = base & (df["time_of_day"] >= start) & (df["time_of_day"] < end)
                df.loc[m, "DUoS_Band"] = band
    return df


# ----------------------------------------------------------------------
# Capacity Market — peak-window charge
#   CM (£) = peak_consumption_MWh × WAF × levy_rate_£/MWh
#   peak window = weekdays 16:00–19:00, Nov–Feb (CM_PEAK_WINDOW)
# The £ charge is ALREADY a full-year figure: the peak window occurs once a
# year and is captured in full by any dataset spanning Nov–Feb. So it must be
# expressed as an equiv p/kWh on the ANNUALISED volume (EAC), NOT on the
# observed-period total_vol — otherwise partial-year HH data (e.g. Oct–May)
# inflates CM by eac/total_vol (~365/days_observed) once the stack re-scales
# it by EAC. It slots into the unit-rate stack alongside volumetric components.
# ----------------------------------------------------------------------
def compute_capacity_market(df, eac, site_id):
    cfg = R.CM_CONFIG
    win = R.CM_PEAK_WINDOW
    levy = cfg.get("levy_rate_per_mwh")
    waf = cfg.get("waf", 1.0)

    mask = (df["month"].isin(win["months"]) &
            (df["time_of_day"] >= win["start_hour"]) &
            (df["time_of_day"] < win["end_hour"]))
    if win.get("weekdays_only", True):
        mask &= df["weekday"] < 5
    peak_kwh = df.loc[mask, "load_kWh"].sum()

    # Did the HH data actually span any of the Nov–Feb peak window?
    observed_peak_months = set(df.loc[df["month"].isin(win["months"]), "month"].unique())
    if not observed_peak_months:
        _warn(f"[{site_id}] CM: HH data does not cover the Nov–Feb peak window — "
              f"peak consumption observed = 0. CM will understate. Use a full year.")

    if levy is None:
        _warn(f"[{site_id}] CM levy rate not set — CM excluded.")
        return {"peak_kwh": peak_kwh, "cm_charge_gbp": np.nan, "cm_equiv_p_kwh": np.nan}

    peak_mwh = peak_kwh / 1000.0
    cm_charge_gbp = peak_mwh * waf * levy           # £ (full-year)
    # equiv p/kWh on ANNUALISED volume (EAC):  £ -> pence (×100) / kWh
    cm_equiv_p_kwh = (cm_charge_gbp * 100.0) / eac if eac else np.nan
    return {"peak_kwh": peak_kwh, "cm_charge_gbp": cm_charge_gbp,
            "cm_equiv_p_kwh": cm_equiv_p_kwh}


# ----------------------------------------------------------------------
# TNUoS — location-specific. Two parts, both returned as equiv p/kWh on EAC:
#   RESIDUAL (£/site/annum): TCR band derived from the site's DUoS tariff
#     name via band_map. "Non-Final Demand" tariffs pay £0 residual.
#   LOCATIONAL (£/kW): zone derived from the site's GSP group via
#     GSP_TO_TNUOS_ZONE; charged on agreed capacity (kW).
# Each part is independent: a site can have residual but no mapped zone
# (locational excluded with a warning) and vice-versa. Never guesses a zone.
# ----------------------------------------------------------------------
def compute_tnuos(meta, eac, site_id, tariff_name):
    tn = load_tnuos()
    if tn is None:
        return {"residual_p_kwh": np.nan, "locational_p_kwh": np.nan,
                "residual_gbp_annum": np.nan, "locational_gbp_annum": np.nan,
                "tcr_band": "", "zone": None}

    # --- residual ---
    residual_gbp = np.nan
    tcr_band = ""
    bm = tn["band_map"].get(tariff_name)
    if bm is None:
        _warn(f"[{site_id}] TNUoS: DUoS tariff '{tariff_name}' not in band map — "
              f"residual excluded.")
    elif bm["non_final"]:
        residual_gbp = 0.0   # Non-Final Demand Site: no residual TNUoS
        tcr_band = "(non-final demand)"
    else:
        tcr_band = bm["tcr_band"]
        residual_gbp = tn["residual"].get(tcr_band, np.nan)
        if np.isnan(residual_gbp):
            _warn(f"[{site_id}] TNUoS: TCR band '{tcr_band}' not in residual table.")

    # --- locational ---
    locational_gbp = np.nan
    gsp = str(meta.get("gsp_group", "") or "").strip()
    zone = tn["gsp_zone"].get(gsp)
    kw = meta.get("agreed_capacity_kVA", np.nan)  # treated as kW per config decision
    if not gsp:
        _warn(f"[{site_id}] TNUoS locational: no GSP group set — excluded "
              f"(set gsp_group in sites.csv).")
    elif zone is None:
        _warn(f"[{site_id}] TNUoS locational: GSP '{gsp}' not in tnuos_gsp_zone.csv "
              f"— excluded, not guessed.")
    elif np.isnan(kw):
        _warn(f"[{site_id}] TNUoS locational: agreed capacity (kW) blank — excluded.")
    else:
        rate = tn["locational"].get(zone, np.nan)
        locational_gbp = rate * kw if not np.isnan(rate) else np.nan

    # convert £/annum -> equiv p/kWh on EAC
    def _equiv(gbp):
        return (gbp * 100.0 / eac) if (eac and not np.isnan(gbp)) else np.nan

    return {
        "residual_gbp_annum": residual_gbp,
        "locational_gbp_annum": locational_gbp,
        "residual_p_kwh": _equiv(residual_gbp),
        "locational_p_kwh": _equiv(locational_gbp),
        "tcr_band": tcr_band,
        "zone": zone,
    }


# ----------------------------------------------------------------------
# Core per-site processing
# ----------------------------------------------------------------------
def process_site(filepath, sites, tariffs):
    """Disk wrapper: read an HH CSV by path, resolve site_id from filename,
    then hand off to process_site_df. Used by the CLI (main())."""
    site_id = os.path.splitext(os.path.basename(filepath))[0]
    df_raw = pd.read_csv(filepath)
    return process_site_df(site_id, df_raw, sites.get(site_id), tariffs)


def process_site_df(site_id, df_raw, meta, tariffs):
    """
    Core per-site computation. Takes a raw HH DataFrame + this site's meta
    dict (or None) + the tariffs lookup. No disk access, so it's callable
    from the CLI, Streamlit, or tests with identical results.
    """
    print(f"\n▶ {site_id}" + (f"  ({meta['site_name']})" if meta and meta.get('site_name') else ""))

    if meta is None:
        _warn(f"[{site_id}] not in {R.SITES_CSV} — cannot resolve DNO/LLFC. Skipped.")
        return None
    dno_id, llfc = meta["dno_id"], meta["llfc"]

    # ------------------------------------------------------------------
    # Resolve the DNO used for BANDS + RATES. For a licensed GDNO this is just
    # the site's DNO. For an Independent DNO (IDNO) we price on the HOST DNO,
    # resolved from the site's GSP group (Relative Price Control pass-through:
    # IDNO bands + rates == host's; verified exactly for ENC in _C). IDNOs may
    # discount below host, so this is a conservative, transparent upper bound.
    # ------------------------------------------------------------------
    idno_name = getattr(R, "IDNO_NAMES", {}).get(dno_id)
    band_dno = dno_id
    host_dno = None
    if idno_name:
        host_dno = getattr(R, "GSP_TO_HOST_DNO", {}).get(_norm_gsp(meta.get("gsp_group")))
        if not host_dno:
            _warn(f"[{site_id}] DNO {dno_id} = {idno_name} (IDNO): GSP group "
                  f"'{meta.get('gsp_group')}' doesn't map to a host DNO — set "
                  f"gsp_group in {R.SITES_CSV}. Skipped.")
            return None
        band_dno = host_dno

    if band_dno not in R.BAND_WINDOWS:
        if idno_name:
            _warn(f"[{site_id}] DNO {dno_id} = {idno_name} (IDNO) -> host DNO "
                  f"{band_dno} has no band windows defined. Skipped.")
        else:
            _warn(f"[{site_id}] DNO '{dno_id}' has no band windows defined. Skipped.")
        return None

    # DUoS tariff: direct (DNO, LLFC) lookup; for an IDNO whose LLFC isn't in
    # the host's rows, map LLFC -> class -> host row (by class).
    tariff = tariffs.get((band_dno, llfc))
    if tariff is None and idno_name:
        tariff = _resolve_idno_tariff(dno_id, llfc, host_dno, tariffs)
        if tariff is not None:
            hint = _idno_llfc_hint(dno_id, llfc)
            print(f"    ↳ IDNO {dno_id} ({idno_name}) priced on host DNO {host_dno} "
                  f"[{R.DNO_NAMES.get(host_dno, host_dno)}]{hint} — RPC pass-through (est.)")
    if tariff is None:
        if idno_name:
            _warn(f"[{site_id}] IDNO {dno_id} ({idno_name}), LLFC {llfc}: couldn't "
                  f"map to a host DNO {host_dno} tariff class (check idno_llfc_map.csv). "
                  f"DUoS reported as NaN.")
        else:
            _warn(f"[{site_id}] no DUoS tariff for (DNO {dno_id}, LLFC {llfc}) in "
                  f"{R.DUOS_TARIFFS_CSV}. Check the LLFC. DUoS reported as NaN.")
        tariff = {"tariff_name": "(not found)", "Red": np.nan, "Amber": np.nan,
                  "Green": np.nan, "fixed_p_day": np.nan, "capacity_p_kva_day": np.nan}

    df = df_raw.copy()
    if "timestamp" not in df.columns or "load" not in df.columns:
        _warn(f"[{site_id}] missing 'timestamp'/'load' columns. Skipped.")
        return None
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.rename(columns={"load": "load_kWh"})
    df["time_of_day"] = df["timestamp"].dt.hour + df["timestamp"].dt.minute / 60.0
    df["weekday"] = df["timestamp"].dt.weekday
    df = assign_bands(df, R.BAND_WINDOWS[band_dno])

    total_vol = df["load_kWh"].sum()
    unique_days = df["timestamp"].dt.date.nunique()
    eac = (total_vol / unique_days) * 365 if unique_days else 0.0
    band_vol = df.groupby("DUoS_Band")["load_kWh"].sum().reindex(
        ["Red", "Amber", "Green"]).fillna(0.0)

    # DUoS volumetric (by band)
    band_rate = {b: tariff[b] for b in ("Red", "Amber", "Green")}
    duos_cost_p = {b: band_vol[b] * band_rate[b] for b in band_rate}
    duos_vol_cost_p = np.nansum(list(duos_cost_p.values()))
    duos_blended_p_kwh = duos_vol_cost_p / total_vol if total_vol else np.nan

    # --- GB flat volumetric levies (RO/CfD/FiT/AAHEDC) ---
    # Track AAHEDC separately so the cost-stack breakdown can show it as its
    # own line without double-counting it inside the levies subtotal.
    gb_flat_rate = 0.0
    aahedc_rate = 0.0
    for name, comp in R.GB_COMPONENTS.items():
        if comp["basis"] != "flat_volumetric":
            continue
        if comp["rate"] is None:
            _warn(f"[{site_id}] GB rate '{name}' unset — excluded.")
            continue
        gb_flat_rate += comp["rate"]
        if name == "AAHEDC":
            aahedc_rate = comp["rate"]
    gb_levies_excl_aahedc = gb_flat_rate - aahedc_rate

    # --- BSUoS: seasonal volumetric, applied per-HH by month, then blended ---
    bs = R.BSUOS_CONFIG
    df["month"] = df["timestamp"].dt.month
    df["bsuos_rate"] = np.where(df["month"].isin(bs["winter_months"]),
                                bs["winter_p_kwh"], bs["summer_p_kwh"])
    bsuos_cost_p = (df["load_kWh"] * df["bsuos_rate"]).sum()
    bsuos_blended_p_kwh = bsuos_cost_p / total_vol if total_vol else np.nan

    # total flat-ish volumetric GB rate (levies + blended BSUoS)
    gb_vol_rate = np.nansum([gb_flat_rate, bsuos_blended_p_kwh])

    # --- Capacity Market: peak-window calc, expressed as equiv p/kWh on EAC ---
    cm = compute_capacity_market(df, eac, site_id)
    cm_equiv_p_kwh = cm["cm_equiv_p_kwh"]

    # --- Fixed daily: DUoS fixed + DUoS capacity*kVA (+ TNUoS when enabled) ---
    duos_fixed = tariff["fixed_p_day"]
    cap_rate = tariff["capacity_p_kva_day"]
    kva = meta.get("agreed_capacity_kVA", np.nan)
    duos_capacity_p_day = (cap_rate * kva) if (not np.isnan(cap_rate) and not np.isnan(kva)) else np.nan
    if (not np.isnan(cap_rate)) and np.isnan(kva):
        _warn(f"[{site_id}] tariff has a capacity charge ({cap_rate} p/kVA/day) "
              f"but agreed_capacity_kVA is blank — capacity cost = NaN.")

    fixed_p_day = np.nansum([duos_fixed, duos_capacity_p_day])
    # TNUoS (location-specific): residual (from DUoS tariff) + locational (from GSP zone)
    tnuos_equiv_p_kwh = np.nan
    tn_res = {"residual_p_kwh": np.nan, "locational_p_kwh": np.nan,
              "residual_gbp_annum": np.nan, "locational_gbp_annum": np.nan,
              "tcr_band": "", "zone": None}
    if R.TNUOS_CONFIG.get("enabled"):
        tn_res = compute_tnuos(meta, eac, site_id, tariff["tariff_name"])
        tnuos_equiv_p_kwh = np.nansum([tn_res["residual_p_kwh"], tn_res["locational_p_kwh"]])
    else:
        _warn(f"[{site_id}] TNUoS not enabled — excluded.")

    fixed_equiv_p_kwh = (fixed_p_day * 365 / eac) if eac else np.nan

    # --- totals ---
    total_vol_noncomm = np.nansum([duos_blended_p_kwh, gb_vol_rate,
                                   cm_equiv_p_kwh, tnuos_equiv_p_kwh])
    total_noncomm = np.nansum([total_vol_noncomm, fixed_equiv_p_kwh])
    base_unit_rate = np.nansum([total_noncomm, R.COMMODITY_BASE_PENCE])

    # ------------------------------------------------------------------
    # COST STACK — every component as p/kWh and £/yr (on EAC), in the order
    # they build up to the bottom-line unit rate. £/yr = p/kWh × EAC / 100.
    # Each row carries a plain-English 'what' so the app can explain it.
    # ------------------------------------------------------------------
    def _yr(p_kwh):
        return (p_kwh * eac / 100.0) if (eac and not np.isnan(p_kwh)) else np.nan

    duos_fixed_equiv = (np.nansum([duos_fixed, duos_capacity_p_day]) * 365 / eac) if eac else np.nan
    cm_estimated = R.CM_CONFIG.get("estimated", False)
    cost_stack = [
        ("DUoS unit (Red/Amber/Green)", duos_blended_p_kwh,
         "Distribution use-of-system charge on each kWh, varying by time-of-day band. "
         "Set by your DNO."),
        ("DUoS fixed + capacity", duos_fixed_equiv,
         "DNO standing charge (£/day) plus capacity charge on agreed kVA, spread over annual volume."),
        ("Government levies (RO/CfD/FiT)", gb_levies_excl_aahedc,
         "Renewables Obligation, Contracts-for-Difference and Feed-in-Tariff policy costs — flat p/kWh."),
        ("AAHEDC", aahedc_rate,
         "Assistance for Areas with High Electricity Distribution Costs — small flat p/kWh."),
        ("BSUoS (balancing)", bsuos_blended_p_kwh,
         "Balancing Services Use of System — cost of keeping the grid balanced; seasonal (summer/winter)."),
        ("Capacity Market" + (" (estimated)" if cm_estimated else ""), cm_equiv_p_kwh,
         "Funds firm capacity. Charged on peak-window use (weekday 16–19, Nov–Feb) × levy. "
         "Levy derived from published EMRS figures; interim rate uses the latest fully-published "
         "delivery year until the current-year figures publish, hence marked estimated."),
        ("TNUoS residual", tn_res["residual_p_kwh"],
         "Transmission network fixed charge by TCR band (derived from your DUoS tariff)."),
        ("TNUoS locational", tn_res["locational_p_kwh"],
         "Transmission network locational charge (£/kW by zone) on agreed capacity."),
        ("Non-commodity subtotal", total_noncomm,
         "Sum of all the above — everything except the wholesale energy block."),
        ("Commodity baseload", R.COMMODITY_BASE_PENCE,
         "The PPA wholesale energy price block."),
        ("BASE UNIT RATE", base_unit_rate,
         "Bottom line: estimated all-in unit rate before shape/imbalance fees."),
    ]
    cost_stack = [{"component": n, "p_per_kWh": p, "gbp_per_year": _yr(p), "what": w}
                  for (n, p, w) in cost_stack]

    df["DUoS_rate_p_kWh"] = df["DUoS_Band"].map(band_rate)
    df["DUoS_cost_pence"] = df["load_kWh"] * df["DUoS_rate_p_kWh"]

    # --- weekday average load profile: 48 half-hour slots + DUoS band per slot.
    # Weekday only (Red/Amber apply on weekdays) — a representative trading day
    # the client can read their shape against. Band is taken from the assigned
    # DUoS_Band (which is set from dno_rates.py windows), so the export carries
    # the banding with it — the dashboard needs no rate knowledge of its own.
    wd = df[df["weekday"] < 5]
    slot = (wd["time_of_day"] * 2).round().astype(int).clip(lower=0, upper=47)
    prof_kwh = wd["load_kWh"].groupby(slot).mean().reindex(range(48))
    prof_band = wd["DUoS_Band"].groupby(slot).agg(
        lambda s: s.mode().iat[0] if not s.mode().empty else "Green").reindex(range(48))
    profile48 = []
    for i in range(48):
        k = prof_kwh.iloc[i]
        b = prof_band.iloc[i]
        profile48.append({
            "slot": i,
            "hhmm": f"{i // 2:02d}:{'30' if i % 2 else '00'}",
            "avg_weekday_kwh": (None if pd.isna(k) else round(float(k), 3)),
            "band": b if isinstance(b, str) else "Green",
        })

    return {
        "site_id": site_id,
        "organisation": meta.get("organisation", ""),
        "site_name": meta["site_name"],
        "dno_id": dno_id,
        "dno_name": (f"{R.DNO_NAMES.get(host_dno, host_dno)} — via {idno_name} "
                     f"[host pass-through]") if idno_name
                    else R.DNO_NAMES.get(dno_id, dno_id),
        "host_dno_id": host_dno if idno_name else dno_id,
        "rate_basis": "IDNO→host pass-through (est.)" if idno_name else "DNO (direct)",
        "llfc": llfc,
        "tariff_name": tariff["tariff_name"],
        "agreed_capacity_kVA": kva,
        "total_volume_kWh": total_vol,
        "days_analysed": unique_days,
        "eac_kWh": eac,
        "red_pct": band_vol["Red"] / total_vol * 100 if total_vol else 0,
        "amber_pct": band_vol["Amber"] / total_vol * 100 if total_vol else 0,
        "green_pct": band_vol["Green"] / total_vol * 100 if total_vol else 0,
        "duos_blended_p_kWh": duos_blended_p_kwh,
        "duos_fixed_p_day": duos_fixed,
        "duos_capacity_p_day": duos_capacity_p_day,
        "gb_levies_p_kWh": gb_flat_rate,
        "bsuos_blended_p_kWh": bsuos_blended_p_kwh,
        "gb_volumetric_p_kWh": gb_vol_rate,
        "cm_peak_kWh": cm["peak_kwh"],
        "cm_charge_gbp": cm["cm_charge_gbp"],
        "cm_equiv_p_kWh": cm_equiv_p_kwh,
        "tnuos_residual_gbp_annum": tn_res["residual_gbp_annum"],
        "tnuos_locational_gbp_annum": tn_res["locational_gbp_annum"],
        "tnuos_tcr_band": tn_res["tcr_band"],
        "tnuos_zone": tn_res["zone"],
        "tnuos_equiv_p_kWh": tnuos_equiv_p_kwh,
        "fixed_p_day_total": fixed_p_day,
        "fixed_equiv_p_kWh": fixed_equiv_p_kwh,
        "total_volumetric_noncomm_p_kWh": total_vol_noncomm,
        "total_noncomm_inc_fixed_p_kWh": total_noncomm,
        "commodity_base_p_kWh": R.COMMODITY_BASE_PENCE,
        "base_unit_rate_p_kWh": base_unit_rate,
        "est_annual_cost_gbp": (base_unit_rate * eac / 100.0) if (eac and not np.isnan(base_unit_rate)) else np.nan,
        "cm_estimated": cm_estimated,
        "cost_stack": cost_stack,
        "_band_vol": band_vol,
        "_band_rate": band_rate,
        "_total_vol": total_vol,
        "_gb_vol_rate": np.nansum([gb_vol_rate, cm_equiv_p_kwh, tnuos_equiv_p_kwh]),
        "_fixed_equiv": fixed_equiv_p_kwh,
        "_profile48": profile48,
        "_detail": df[["timestamp", "load_kWh", "DUoS_Band",
                       "DUoS_rate_p_kWh", "DUoS_cost_pence"]],
    }


# ----------------------------------------------------------------------
# Tariff-structure comparison (same total cost, different shape exposure)
# ----------------------------------------------------------------------
def build_tariff_structures(res):
    band_vol = res["_band_vol"]
    band_rate = res["_band_rate"]
    total_vol = res["_total_vol"]
    adder = np.nansum([res["_gb_vol_rate"], res["_fixed_equiv"]])

    duos_cost = {b: band_vol[b] * band_rate[b] for b in band_rate}
    total_duos = np.nansum(list(duos_cost.values()))
    peak_vol = band_vol["Red"] + band_vol["Amber"]
    offpeak_vol = band_vol["Green"]

    passthrough = {b: np.nansum([band_rate[b], adder]) for b in band_rate}
    tri_rate = dict(passthrough)
    peak_duos = (duos_cost["Red"] + duos_cost["Amber"]) / peak_vol if peak_vol else np.nan
    offpeak_duos = duos_cost["Green"] / offpeak_vol if offpeak_vol else np.nan
    two_rate = {"Peak": np.nansum([peak_duos, adder]),
                "Off-peak": np.nansum([offpeak_duos, adder])}
    blended = total_duos / total_vol if total_vol else np.nan
    fixed = {"Flat": np.nansum([blended, adder])}
    return {"full_passthrough": passthrough, "tri_rate": tri_rate,
            "two_rate": two_rate, "fixed": fixed}


def profile_shape_note(res):
    """Neutral, non-prescriptive description of the site's load shape from the
    HH data. Deliberately does NOT recommend a tariff structure: on the
    observed profile all four structures recover the same true non-commodity
    cost, so the structure choice is a certainty-vs-exposure decision (and a
    question of the supplier's premium per structure), not a saving. Use the
    benchmark table + supplier quote for that."""
    red = res["red_pct"]
    amber = res["amber_pct"]
    green = res["green_pct"]
    if np.isnan(red):
        return "n/a — rates incomplete for this site"
    if red < 3 and green > 70:
        shape = "Flat / off-peak-heavy"
    elif red > 12:
        shape = "Peaky (high Red-band share)"
    elif green > 55:
        shape = "Off-peak skewed"
    else:
        shape = "Balanced"
    return (f"{shape} — {red:.0f}% Red / {amber:.0f}% Amber / {green:.0f}% Green. "
            f"All structures recover the same true non-commodity cost on this "
            f"profile; the choice is certainty vs exposure and the supplier's "
            f"premium per structure — not a saving.")


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------
def main():
    os.makedirs(HH_DIR, exist_ok=True)
    os.makedirs(OUT_DIR, exist_ok=True)

    sites = load_sites()
    tariffs = load_duos_tariffs()
    files = sorted(glob.glob(os.path.join(HH_DIR, "*.csv")))
    files = [f for f in files if not os.path.basename(f).startswith("_")]
    if not files:
        print(f"No HH CSVs in {HH_DIR}. Drop exports there and re-run.")
        return

    print("=" * 64)
    print(f"PPA NON-COMMODITY MODELLER — {len(files)} site(s), "
          f"{len(tariffs)} DUoS tariffs loaded")
    print("=" * 64)

    rows = []
    prof_rows = []
    for fp in files:
        res = process_site(fp, sites, tariffs)
        if res is None:
            continue
        res["_detail"].to_csv(os.path.join(OUT_DIR, f"{res['site_id']}_detail.csv"), index=False)
        for pr in res.get("_profile48", []):
            prof_rows.append({"organisation": res.get("organisation", ""),
                              "site_id": res["site_id"], "site_name": res["site_name"],
                              "slot": pr["slot"], "hhmm": pr["hhmm"],
                              "avg_weekday_kwh": pr["avg_weekday_kwh"], "band": pr["band"]})
        pd.DataFrame([{k: v for k, v in res.items() if not k.startswith("_")}]).to_csv(
            os.path.join(OUT_DIR, f"{res['site_id']}_summary.csv"), index=False)

        t = build_tariff_structures(res)
        rows.append({
            "organisation": res.get("organisation", ""),
            "site_id": res["site_id"], "site_name": res["site_name"],
            "dno": res["dno_id"], "llfc": res["llfc"],
            "tariff": res["tariff_name"],
            "eac_kWh": round(res["eac_kWh"], 0),
            "est_annual_cost_gbp": round(res["est_annual_cost_gbp"], 0),
            "red_%": round(res["red_pct"], 1), "amber_%": round(res["amber_pct"], 1),
            "green_%": round(res["green_pct"], 1),
            "est_unit_p_kWh": round(res["base_unit_rate_p_kWh"], 2),
            "fixed_Flat": round(t["fixed"]["Flat"], 2),
            "two_Peak": round(t["two_rate"]["Peak"], 2),
            "two_Off": round(t["two_rate"]["Off-peak"], 2),
            "tri_Red": round(t["tri_rate"]["Red"], 2),
            "tri_Amber": round(t["tri_rate"]["Amber"], 2),
            "tri_Green": round(t["tri_rate"]["Green"], 2),
            "profile": profile_shape_note(res),
        })
        print(f"  DNO {res['dno_id']} {res['dno_name']} | LLFC {res['llfc']} "
              f"| {res['tariff_name']}")
        print(f"  EAC {res['eac_kWh']:,.0f} kWh  R/A/G "
              f"{res['red_pct']:.0f}/{res['amber_pct']:.0f}/{res['green_pct']:.0f}%  "
              f"est {res['base_unit_rate_p_kWh']:.2f} p/kWh  "
              f"(£{res['est_annual_cost_gbp']:,.0f}/yr)")
        print(f"  → {rows[-1]['profile']}")

    if rows:
        port = pd.DataFrame(rows)
        port.to_csv(os.path.join(OUT_DIR, "portfolio_comparison.csv"), index=False)
        if prof_rows:
            pd.DataFrame(prof_rows).to_csv(
                os.path.join(OUT_DIR, "portfolio_profiles.csv"), index=False)
        print("\n" + "=" * 64 + "\nPORTFOLIO COMPARISON\n" + "=" * 64)
        print(port.to_string(index=False))
        print(f"\nOutputs -> {OUT_DIR}")


if __name__ == "__main__":
    main()
