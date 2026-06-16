"""
dno_rates.py  —  THE RULEBOOK (config you maintain)
================================================================
Holds everything that isn't a per-site fact:
  - BAND_WINDOWS  : authoritative Red/Amber/Green time windows per DNO,
                    transcribed from the 2026/27 LC14 Statement of Charges.
  - GB_COMPONENTS : GB-wide non-commodity charges (levies, TNUoS, BSUoS,
                    CM, AAHEDC), each tagged fixed vs volumetric.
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
    "22": {  # South West England (NGED) — weekend Amber
        "weekday": {"Red": [(17.0, 19.0)], "Amber": [(7.5, 17.0), (19.0, 21.5)]},
        "weekend": {"Amber": [(16.5, 19.5)]},
    },
    "23": {  # Yorkshire (NPg)
        "weekday": {"Red": [(16.0, 19.5)], "Amber": [(8.0, 16.0), (19.5, 22.0)]},
        "weekend": {},
    },
    # 21 (South Wales) intentionally omitted — no customers there.
}

# Human-readable DNO names (for output only)
DNO_NAMES = {
    "10": "Eastern (UKPN)",            "11": "East Midlands (NGED)",
    "12": "Greater London (UKPN)",     "13": "Merseyside & N Wales (SPEN)",
    "14": "West Midlands (NGED)",      "15": "North East (NPg)",
    "16": "North West (ENWL)",         "17": "North Scotland (SSEN)",
    "18": "South Scotland (SPEN)",     "19": "South East (UKPN)",
    "20": "Southern (SSEN)",           "22": "South West (NGED)",
    "23": "Yorkshire (NPg)",
}


# ----------------------------------------------------------------------
# GB-WIDE NON-COMMODITY COMPONENTS (not DNO-specific)
# Each tagged `volumetric` (p/kWh, flexes with shape) or `fixed` (p/day).
# None = not yet entered; the engine warns and reports NaN rather than guess.
# ----------------------------------------------------------------------
GB_COMPONENTS = {
    "Renewables Ob. (RO)": {"rate": 2.55, "unit": "p/kWh", "basis": "volumetric"},
    "CfD Levy":            {"rate": 1.12, "unit": "p/kWh", "basis": "volumetric"},
    "FiT & Others":        {"rate": 2.09, "unit": "p/kWh", "basis": "volumetric"},
    "TNUoS":           {"rate": None, "unit": "p/day", "basis": "fixed"},       # TODO
    "BSUoS":           {"rate": None, "unit": "p/kWh", "basis": "volumetric"},  # TODO
    "Capacity Market": {"rate": None, "unit": "p/kWh", "basis": "volumetric"},  # TODO
    "AAHEDC":          {"rate": None, "unit": "p/kWh", "basis": "volumetric"},  # TODO
}

# The core PPA wholesale block (p/kWh). Set per modelling run.
COMMODITY_BASE_PENCE = 7.50

# Path to the extracted DUoS rate table (produced by extract_duos_tariffs.py)
DUOS_TARIFFS_CSV = "duos_tariffs.csv"

# Path to your site register (site_id, dno_id, llfc, agreed_capacity_kVA)
SITES_CSV = "sites.csv"
