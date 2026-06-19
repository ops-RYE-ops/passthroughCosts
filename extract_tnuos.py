"""
extract_tnuos.py  —  TNUoS rate extractor (LC14 TNUoS workbook)
================================================================
Extracts the three things the engine needs, verbatim, into CSVs:

  tnuos_locational.csv   zone, zone_name, hh_demand_gbp_per_kw
  tnuos_residual.csv     tcr_band, gbp_per_site_per_annum
  tnuos_band_map.csv     duos_tariff_name -> tcr_band (or 'n/a' marker)

NO VALUE IS INVENTED — cells read as-is.

USAGE
    python extract_tnuos.py "2026_27 TNUoS charges (LC14).xlsx"
"""

import sys
import csv
import warnings
import openpyxl

warnings.filterwarnings("ignore")

SHEET_LOC = "Summary Zonal Locational Import"
SHEET_RES = "Summary Non-Locational Demand R"
SHEET_MAP = "TNUoS Mapping 202627"


def _norm_band(s):
    """Normalise TCR band labels so map & residual table join cleanly.
    e.g. 'LV_NoMIC_1' and 'LV_NOMIC_1' -> 'LV_NOMIC_1'."""
    return str(s).strip().upper().replace(" ", "")


def extract(path):
    wb = openpyxl.load_workbook(path, data_only=True)

    # --- locational £/kW by zone ---
    ws = wb[SHEET_LOC]
    loc = []
    for r in range(2, ws.max_row + 1):
        z = ws.cell(r, 1).value
        if z is None:
            continue
        loc.append({
            "zone": int(z),
            "zone_name": str(ws.cell(r, 2).value or "").strip(),
            "hh_demand_gbp_per_kw": ws.cell(r, 3).value,
        })

    # --- residual £/site/annum by TCR band ---
    ws = wb[SHEET_RES]
    res = []
    for r in range(2, ws.max_row + 1):
        band = ws.cell(r, 1).value
        val = ws.cell(r, 2).value
        if band is None:
            continue
        res.append({
            "tcr_band": _norm_band(band),
            "tcr_band_raw": str(band).strip(),
            "gbp_per_site_per_annum": val,
        })

    # --- DUoS tariff name -> TCR band mapping ---
    ws = wb[SHEET_MAP]
    # find the header row ('DUoS Tariff name')
    hdr = None
    for r in range(1, 12):
        if ws.cell(r, 1).value and "duos tariff name" in str(ws.cell(r, 1).value).lower():
            hdr = r
            break
    mp = []
    if hdr:
        for r in range(hdr + 1, ws.max_row + 1):
            name = ws.cell(r, 1).value
            band = ws.cell(r, 2).value
            if name is None:
                continue
            band_str = str(band).strip() if band is not None else ""
            is_na = band_str.lower().startswith("n/a")
            mp.append({
                "duos_tariff_name": str(name).strip(),
                "tcr_band": "" if is_na else _norm_band(band_str),
                "tcr_band_raw": band_str,
                "non_final_demand": is_na,
            })

    return loc, res, mp


def _write(path, rows, fields):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def main():
    if len(sys.argv) < 2:
        print('Usage: python extract_tnuos.py "<TNUoS workbook>.xlsx"')
        sys.exit(1)
    path = sys.argv[1]
    print(f"Extracting TNUoS from: {path}")
    loc, res, mp = extract(path)

    _write("tnuos_locational.csv", loc, ["zone", "zone_name", "hh_demand_gbp_per_kw"])
    _write("tnuos_residual.csv", res, ["tcr_band", "tcr_band_raw", "gbp_per_site_per_annum"])
    _write("tnuos_band_map.csv", mp,
           ["duos_tariff_name", "tcr_band", "tcr_band_raw", "non_final_demand"])

    print(f"  Locational zones: {len(loc)}  -> tnuos_locational.csv")
    print(f"  Residual bands:   {len(res)} -> tnuos_residual.csv")
    print(f"  Tariff->band map: {len(mp)} -> tnuos_band_map.csv")


if __name__ == "__main__":
    main()
