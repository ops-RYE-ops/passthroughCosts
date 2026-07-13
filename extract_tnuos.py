"""
extract_tnuos.py  —  TNUoS rate extractor (LC14 TNUoS workbook)
================================================================
Extracts the three things the engine needs, verbatim, into CSVs:

  tnuos_locational.csv   zone, zone_name, hh_demand_gbp_per_kw
  tnuos_residual.csv     tcr_band, gbp_per_site_per_day, gbp_per_site_per_annum
                         (NESO publishes £/site/DAY; per_annum = per_day × 365)
  tnuos_band_map.csv     duos_tariff_name -> tcr_band (or 'n/a' marker)

NO VALUE IS INVENTED — cells read as-is.

Optionally also builds the GSP-group -> TNUoS-zone map, by matching REGION
NAME between the TNUoS charges file and Elexon's Zones-to-GSP file. This is
essential because the two sources use DIFFERENT zone numberings (Elexon
Zone 3 = London; the TNUoS charges Zone 12 = London) — matching by zone
number would mis-price every region. Output: tnuos_gsp_zone.csv.

USAGE
    python extract_tnuos.py "2026_27 TNUoS charges (LC14).xlsx" \
        ["Zones to GSP Groups.csv"]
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


def _norm_region(s):
    """Normalise a region name so the TNUoS-charge name and the Elexon name
    match despite spelling differences. e.g. 'North Western'/'North West',
    'N Wales & Mersey'/'Merseyside & North Wales', 'South of Scotland'/
    'Southern Scotland'."""
    s = str(s).strip().lower()
    s = s.replace("&", "and").replace(".", " ")
    s = " ".join(s.split())
    aliases = {
        "north western": "north west",
        "n wales and mersey": "merseyside and north wales",
        "n wales and merseyside": "merseyside and north wales",
        "southern scotland": "south of scotland",
        "northern scotland": "north of scotland",
        "south east": "south eastern",
        "east of england": "eastern",
    }
    return aliases.get(s, s)


def build_gsp_zone_map(tnuos_path, elexon_path):
    """Match each GSP group to its TNUoS charge zone BY REGION NAME.
    Returns (rows, unmatched) where rows are dicts for tnuos_gsp_zone.csv."""
    wb = openpyxl.load_workbook(tnuos_path, data_only=True)
    ws = wb[SHEET_LOC]
    # TNUoS charge zones: normalised region name -> (zone, raw name, £/kW)
    tnuos_by_name = {}
    for r in range(2, ws.max_row + 1):
        z = ws.cell(r, 1).value
        if z is None:
            continue
        nm = str(ws.cell(r, 2).value or "").strip()
        tnuos_by_name[_norm_region(nm)] = {
            "zone": int(z), "zone_name": nm, "gbp_per_kw": ws.cell(r, 3).value}

    rows, unmatched = [], []
    with open(elexon_path, newline="") as f:
        for row in csv.DictReader(f):
            gsp = (row.get("GSP Group ") or row.get("GSP Group") or "").strip()
            desc = (row.get("GSP Group Description ")
                    or row.get("GSP Group Description") or "").strip()
            if not gsp.startswith("_"):
                continue   # skip interconnector/blank rows
            match = tnuos_by_name.get(_norm_region(desc))
            if match is None:
                unmatched.append((gsp, desc))
                continue
            rows.append({
                "gsp_group": gsp,
                "gsp_description": desc,
                "tnuos_zone": match["zone"],
                "tnuos_zone_name": match["zone_name"],
                "hh_demand_gbp_per_kw": match["gbp_per_kw"],
            })
    return rows, unmatched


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

    # --- residual by TCR band ---
    # NESO publishes the TCR banded demand residual as £/site/DAY (levied per
    # meter, per day, all year). The engine charges an ANNUAL figure, so we
    # write BOTH: the raw daily cell and the annualised value (× 365). Writing
    # the daily value straight into gbp_per_site_per_annum was a 365× under-count.
    ws = wb[SHEET_RES]
    res = []
    for r in range(2, ws.max_row + 1):
        band = ws.cell(r, 1).value
        val = ws.cell(r, 2).value   # £/site/DAY as published by NESO
        if band is None:
            continue
        per_day = None if val is None else float(val)
        per_annum = None if per_day is None else per_day * 365.0
        res.append({
            "tcr_band": _norm_band(band),
            "tcr_band_raw": str(band).strip(),
            "gbp_per_site_per_day": per_day,
            "gbp_per_site_per_annum": per_annum,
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
    _write("tnuos_residual.csv", res,
           ["tcr_band", "tcr_band_raw", "gbp_per_site_per_day", "gbp_per_site_per_annum"])
    _write("tnuos_band_map.csv", mp,
           ["duos_tariff_name", "tcr_band", "tcr_band_raw", "non_final_demand"])

    print(f"  Locational zones: {len(loc)}  -> tnuos_locational.csv")
    print(f"  Residual bands:   {len(res)} -> tnuos_residual.csv")
    print(f"  Tariff->band map: {len(mp)} -> tnuos_band_map.csv")

    # Optional: GSP -> zone map from the Elexon file (matched by region name)
    if len(sys.argv) >= 3:
        elexon_path = sys.argv[2]
        gsp_rows, unmatched = build_gsp_zone_map(path, elexon_path)
        _write("tnuos_gsp_zone.csv", gsp_rows,
               ["gsp_group", "gsp_description", "tnuos_zone",
                "tnuos_zone_name", "hh_demand_gbp_per_kw"])
        print(f"  GSP->zone map:    {len(gsp_rows)} groups -> tnuos_gsp_zone.csv "
              f"(matched by region name)")
        if unmatched:
            print(f"  ⚠️  {len(unmatched)} GSP group(s) UNMATCHED — add an alias in "
                  f"_norm_region(): {unmatched}")


if __name__ == "__main__":
    main()
