"""
dno_rates.py  —  THE RULEBOOK (config you maintain)
================================================================
Holds everything that isn't a per-site fact:
  - BAND_WINDOWS  : authoritative Red/Amber/Green time windows per DNO,
                    transcribed from the 2026/27 LC14 Statement of Charges.
  - GB_COMPONENTS : GB-wide non-commodity charges (levies, TNUoS, BSUoS,
                    CM, AAHEDC), each tagged fixed vs volumetric.
  - IDNO_NAMES    : MPAN distributor ids for Independent DNOs — so a site on
                    an IDNO is flagged BY NAME (source that operator's data)
                    instead of silently skipped.
  - COMMODITY_BASE_PENCE : the PPA wholesale block.

DUoS RATES are NOT hardcoded here. They live in duos_tariffs.csv (one row
per DNO+LLFC, extracted verbatim from the statement). The engine looks them
up by each site's (DNO, LLFC), which you declare in sites.csv. This keeps
the "which tariff class" decision where it belongs — on the meter — instead
of baked into code.

UNITS
  unit charges -> p/kWh   |   fixed -> p/MPAN/day   |   capacity -> p/kVA/day
================================================================
"""

# ----------------------------------------------------------------------
# BAND WINDOWS  —  authoritative, from the 2026/27 LC14 Statement of Charges.
# Time-of-day in 24h decimal (16.5 = 16:30); windows are [start, end).
# "Monday to Friday (including Bank Holidays)" => bank holidays = weekday.
# Anything not Red/Amber falls through to Green.
#
# NOTE: these SUPERSEDE the earlier dno_rules.csv windows. Differences the
# statement corrected include: LPN split Red (11-14 & 16-19); North Scotland
# single Red 16-19 with weekend Amber 12-20; Southern weekend Amber 09:30-21:30;
# North West weekend Amber 16-19.
# ----------------------------------------------------------------------
BAND_WINDOWS = {
    "10": {  # Eastern (UKPN)
        "weekday": {"Red": [(16.0, 19.0)], "Amber": [(7.0, 16.0), (19.0, 23.0)]},
        "weekend": {},
    },
    "11": {  # East Midlands (NGED)
        "weekday": {"Red": [(16.0, 19.0)], "Amber": [(7.5, 16.0), (19.0, 21.0)]},
        "weekend": {},
    },
    "12": {  # Greater London (UKPN) — split Red
        "weekday": {"Red": [(11.0, 14.0), (16.0, 19.0)],
                    "Amber": [(7.0, 11.0), (14.0, 16.0), (19.0, 23.0)]},
        "weekend": {},
    },
    "13": {  # MANWEB / N Wales, Merseyside (SPEN) — weekend Amber
        "weekday": {"Red": [(16.5, 19.5)], "Amber": [(8.0, 16.5), (19.5, 22.5)]},
        "weekend": {"Amber": [(16.0, 20.0)]},
    },
    "14": {  # West Midlands (NGED)
        "weekday": {"Red": [(16.0, 19.0)], "Amber": [(7.5, 16.0), (19.0, 21.0)]},
        "weekend": {},
    },
    "15": {  # Northeast England (NPg)
        "weekday": {"Red": [(16.0, 19.5)], "Amber": [(8.0, 16.0), (19.5, 22.0)]},
        "weekend": {},
    },
    "16": {  # North West (ENWL) — weekend Amber
        "weekday": {"Red": [(16.0, 19.0)], "Amber": [(9.0, 16.0), (19.0, 20.5)]},
        "weekend": {"Amber": [(16.0, 19.0)]},
    },
    "17": {  # North Scotland (SSEN) — weekend Amber, single weekday Red
        "weekday": {"Red": [(16.0, 19.0)], "Amber": [(7.0, 16.0), (19.0, 21.0)]},
        "weekend": {"Amber": [(12.0, 20.0)]},
    },
    "18": {  # Central & Southern Scotland (SPEN) — weekend Amber
        "weekday": {"Red": [(16.5, 19.5)], "Amber": [(8.0, 16.5), (19.5, 22.5)]},
        "weekend": {"Amber": [(16.0, 20.0)]},
    },
    "19": {  # South East (UKPN)
        "weekday": {"Red": [(16.0, 19.0)], "Amber": [(7.0, 16.0), (19.0, 23.0)]},
        "weekend": {},
    },
    "20": {  # Southern England (SSEN) — weekend Amber
        "weekday": {"Red": [(16.5, 19.5)], "Amber": [(7.0, 16.5), (19.5, 22.0)]},
        "weekend": {"Amber": [(9.5, 21.5)]},
    },
    "21": {  # South Wales (NGED) — from the 2026/27 statement, Annex 1.
        # Weekday (Mon–Fri incl. Bank Holidays, All Year):
        #   Red 17:00–19:30; Amber 07:30–17:00 & 19:30–22:00; Green otherwise.
        # Weekend (All Year): Amber 12:00–13:00 & 16:00–21:00; Green otherwise.
        "weekday": {"Red": [(17.0, 19.5)], "Amber": [(7.5, 17.0), (19.5, 22.0)]},
        "weekend": {"Amber": [(12.0, 13.0), (16.0, 21.0)]},
    },
    "22": {  # South West England (NGED) — weekend Amber
        "weekday": {"Red": [(17.0, 19.0)], "Amber": [(7.5, 17.0), (19.0, 21.5)]},
        "weekend": {"Amber": [(16.5, 19.5)]},
    },
    "23": {  # Yorkshire (NPg)
        "weekday": {"Red": [(16.0, 19.5)], "Amber": [(8.0, 16.0), (19.5, 22.0)]},
        "weekend": {},
    },
}

# Human-readable DNO names (for output only)
DNO_NAMES = {
    "10": "Eastern (UKPN)",            "11": "East Midlands (NGED)",
    "12": "Greater London (UKPN)",     "13": "Merseyside & N Wales (SPEN)",
    "14": "West Midlands (NGED)",      "15": "North East (NPg)",
    "16": "North West (ENWL)",         "17": "North Scotland (SSEN)",
    "18": "South Scotland (SPEN)",     "19": "South East (UKPN)",
    "20": "Southern (SSEN)",           "21": "South Wales (NGED)",
    "22": "South West (NGED)",         "23": "Yorkshire (NPg)",
}


# ----------------------------------------------------------------------
# INDEPENDENT DNOs (IDNOs)  —  MPAN distributor ids 24+.
# These are not licensed GDNO regions, so they have no band windows or DUoS
# rows here. An IDNO operates under a Relative Price Control: its charges are
# benchmarked to (and capped relative to) the host GDNO for the area. We do
# NOT proxy or guess — instead the engine flags a site on an IDNO BY NAME so
# you can source that operator's own charging statement and load it via:
#   python extract_duos_tariffs.py "<file>.xlsx" --dno-id <id> --append
# then add its band windows above once confirmed from the statement text.
#
# Source: Elexon / MPAN distributor id list. Extend as new IDNOs are licensed.
# ----------------------------------------------------------------------
IDNO_NAMES = {
    "24": "Independent Power Networks Ltd",
    "25": "ESP Electricity",
    "26": "Energetics Electricity Ltd",
    "27": "The Electricity Network Company Ltd (ENC)",
    "29": "Harlaxton Energy Networks",
    "30": "Leep Electricity Networks Ltd",
    "31": "UK Power Distribution Ltd",
    "32": "Energy Assets Networks Limited",
    "33": "Eclipse Power Networks Limited",
    "34": "mua Electricity",
    "35": "Fulcrum Electricity Assets Ltd",
    "36": "Vattenfall Networks Ltd",
    "37": "Forbury Assets Limited",
    "38": "Indigo Power Limited",
}

# An IDNO LLFC -> tariff-class + host-GSP mapping (one row per (idno_id, llfc)).
# Used to resolve an IDNO meter's LLFC to a tariff class, which is then priced
# on the host DNO's equivalent row (see GSP_TO_HOST_DNO). Built from an
# operator's published LLFC mapping (e.g. ENC/GTC). Missing file -> the engine
# can't class-resolve an IDNO meter and warns rather than guessing.
IDNO_LLFC_MAP_CSV = "idno_llfc_map.csv"

# GSP group -> host GDNO (MPAN distributor id). An IDNO site is priced on its
# HOST DNO's bands + rates, resolved from the site's GSP group. This is the
# Relative Price Control "pass-through" assumption: verified exactly for ENC in
# _C (bands and rates identical to London/UKPN 12). IDNOs may discount below
# host, so host rates are a conservative (slightly high) upper bound — kept as
# a transparent estimate rather than under-quoting.
#   Standard Elexon GSP group -> PES/GDNO region:
GSP_TO_HOST_DNO = {
    "_A": "10",   # Eastern (UKPN EPN)
    "_B": "11",   # East Midlands (NGED)
    "_C": "12",   # London (UKPN LPN)
    "_D": "13",   # Merseyside & N Wales / MANWEB (SPEN)
    "_E": "14",   # West Midlands (NGED)
    "_F": "15",   # North East (NPg)
    "_G": "16",   # North West (ENWL)
    "_H": "20",   # Southern (SSEN)
    "_J": "19",   # South East / SEEBOARD (UKPN SPN)
    "_K": "21",   # South Wales (NGED)
    "_L": "18",   # South Scotland (SPEN)
    "_M": "23",   # Yorkshire (NPg)
    "_N": "22",   # South West (NGED)
    "_P": "17",   # North Scotland (SSEN)
}


# ----------------------------------------------------------------------
# GB-WIDE NON-COMMODITY COMPONENTS (not DNO-specific)
# These are NOT all simple flat adders — several have real mechanics:
#   - "flat_volumetric": one p/kWh on every unit (RO, CfD, FiT, AAHEDC)
#   - "seasonal_volumetric": p/kWh that differs summer vs winter (BSUoS)
#   - "capacity_market": peak-window calc (see CM_CONFIG below)
#   - TNUoS is location-specific, handled separately (see TNUOS_CONFIG).
# None = not yet entered; the engine warns and reports NaN rather than guess.
# ----------------------------------------------------------------------
GB_COMPONENTS = {
    # Government levies — flat volumetric p/kWh.
    # Sourced Jul-2026 from published 2026/27 rates (Ofgem/BEIS/LCCC itemisation);
    # corroborated by 5 real Octopus quotes (verified ~identical), not calibrated to them.
    # The old "FiT & Others" 2.09 catch-all is now split into its real constituents,
    # and the Nuclear RAB levy (Sizewell C, live Dec-2025) added.
    "Renewables Ob. (RO)": {"rate": 2.87,   "basis": "flat_volumetric"},  # was 2.55; net of ROC recycle
    "CfD Levy":            {"rate": 0.95,   "basis": "flat_volumetric"},  # was 1.12
    # --- constituents of the former "FiT & Others" 2.09 bucket ---
    "FiT":                 {"rate": 0.85,   "basis": "flat_volumetric"},
    "EII support":         {"rate": 0.19,   "basis": "flat_volumetric"},  # Energy-Intensive Industries exemption recovery
    "BICS":                {"rate": 0.18,   "basis": "flat_volumetric"},  # British Industry Supercharger
    "Elexon / BSC":        {"rate": 0.018,  "basis": "flat_volumetric"},
    # Nuclear Regulated Asset Base levy — Sizewell C funding, new from Dec-2025
    "Nuclear RAB":         {"rate": 0.41,   "basis": "flat_volumetric"},
    # AAHEDC 2026/27 (quote-verified)
    "AAHEDC":              {"rate": 0.046,  "basis": "flat_volumetric"},
}

# BSUoS — seasonal volumetric (p/kWh). 2026/27 final-draft rates.
# ESO charging-year season convention: Summer = Apr–Sep, Winter = Oct–Mar.
# Applied at HH granularity by the month of each half-hour.
BSUOS_CONFIG = {
    "summer_p_kwh": 1.42,   # ≈ £14.21/MWh
    "winter_p_kwh": 1.19,   # ≈ £11.93/MWh
    "summer_months": {4, 5, 6, 7, 8, 9},
    "winter_months": {10, 11, 12, 1, 2, 3},
}

# Capacity Market — NOT a flat rate.
#   CM_charge (£) = peak_consumption_MWh × WAF × levy_rate_£_per_MWh
# Peak window = weekdays 16:00–19:00, 1 Nov – end Feb (see CM_PEAK_WINDOW).
# WAF (Gross Demand Weighting Factor) ~1.01–1.02.
#
# Levy rate is DERIVED from published EMRS figures, not supplier-quoted:
#   rate (£/MWh of peak demand) = Total Annual Capacity Payments
#                                 ÷ Total Gross Demand for Periods of High Demand
# (EMRS "Key Figures for Payments"; formula per EMRS G15 §7, Fig.3 — the monthly
#  weighting factors sum to 100% over the DY, so the annual charge on a site's
#  full peak-window MWh needs the ~1.01 gross-up WAF only, NOT a monthly factor.)
CM_CONFIG = {
    # DY2026/27 figures are not yet published — §9 (Total Annual Capacity Payments)
    # and §12 (Total Gross Demand, high-demand periods) are blank in the 2026/27
    # Key Figures doc, first populated ~end-July 2026 with provisional schedules.
    # INTERIM: use the latest fully-published DY (2025/26 revised, Rev17):
    #   £1,892,071,536.46 / 10,666,580.16 MWh = £177.4/MWh.
    # (Provisional-basis alternative = £163.6/MWh.) Keep estimated=True until the
    # 2026/27 provisional lands, then set the DY2026/27 rate and estimated=False.
    # NB DY2026/27 capacity was largely procured in the high-clearing T-4 2022
    # auction (£63,000/MW), so the 2026/27 rate may come in above £177.
    "levy_rate_per_mwh": 177.4,  # £/MWh of peak-window consumption (EMRS 2025/26 revised; interim proxy)
    "estimated": True,           # True: 2025/26 basis used as 2026/27 proxy — mark CM as estimated
    "waf": 1.01,                 # Gross Demand Weighting Factor (~1.01–1.02)
}
CM_PEAK_WINDOW = {
    "months": {11, 12, 1, 2},    # Nov, Dec, Jan, Feb
    "start_hour": 16.0,
    "end_hour": 19.0,            # [16:00, 19:00)
    "weekdays_only": True,
}

# TNUoS — location-specific, NOT GB-wide. Two parts:
#   - LOCATIONAL: £/kW on agreed capacity (kW), by TRANSMISSION ZONE (1–14).
#       Zones are NOT the same as DNO IDs. A site's zone is derived from its
#       GSP group (supply with the site data). See GSP_TO_TNUOS_ZONE below.
#   - RESIDUAL: £/site/annum by TCR band. The site's TCR band is derived
#       automatically from its DUoS tariff name via tnuos_band_map.csv —
#       no manual band entry needed. "Non-Final Demand" tariffs pay £0 residual.
# Built by extract_tnuos.py from the LC14 TNUoS workbook.
TNUOS_CONFIG = {
    "locational_csv": "tnuos_locational.csv",
    "residual_csv":   "tnuos_residual.csv",
    "band_map_csv":   "tnuos_band_map.csv",
    "gsp_zone_csv":   "tnuos_gsp_zone.csv",   # GSP group -> TNUoS zone (built by extractor)
    "enabled": True,
}

# GSP group -> TNUoS zone is read from gsp_zone_csv (built by extract_tnuos.py
# by matching REGION NAME between the TNUoS charges file and Elexon's
# Zones-to-GSP file — NOT by zone number, since the two sources number zones
# differently). The engine loads it at runtime; if the file is missing, the
# locational charge is excluded with a warning (never guessed).

# The core PPA wholesale block (p/kWh). This is RYE's FIXED sleeved PPA commodity
# price — locked for the 5-year term, not a spot or forward reference. Overridable
# per run in the app sidebar.
COMMODITY_BASE_PENCE = 7.5550

# Path to the extracted DUoS rate table (produced by extract_duos_tariffs.py)
DUOS_TARIFFS_CSV = "duos_tariffs.csv"

# Path to your site register
SITES_CSV = "sites.csv"
