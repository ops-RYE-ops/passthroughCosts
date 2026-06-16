"""
extract_duos_tariffs.py  —  one-off / re-runnable DUoS rate extractor
================================================================
Parses a DNO LC14 "Statement of Charges" workbook (Annex 1, one sheet
per DNO) and produces a clean, flat duos_tariffs.csv keyed by
(dno_id, llfc) with every charge component, taken VERBATIM from the cells.

It also writes band_blocks_dump.txt — the raw time-band text for each DNO
so you can eyeball/confirm the Red/Amber/Green windows before they go into
the model. (Band parsing is done separately & checked by a human because
the layouts vary; rates are structured and safe to auto-extract.)

NO VALUE IS EVER INVENTED. Cells are read as-is; blanks stay blank.

USAGE
    python extract_duos_tariffs.py "2026_27 DNO statement of charges (LC14).xlsx"
"""

import sys
import re
import csv
import openpyxl

# Column positions are identical across all 13 sheets (verified).
COL = {
    "tariff_name": 1,
    "open_llfc": 2,
    "pcs": 3,
    "red_p_kwh": 4,
    "amber_p_kwh": 5,
    "green_p_kwh": 6,
    "fixed_p_mpan_day": 7,
    "capacity_p_kva_day": 8,
    "exceeded_cap_p_kva_day": 9,
    "reactive_p_kvarh": 10,
    "closed_llfc": 11,
}

OUT_TARIFFS = "duos_tariffs.csv"
OUT_BANDS = "band_blocks_dump.txt"


def find_header_row(ws):
    """Locate the row whose col-1 == 'Tariff name'."""
    for r in range(1, 30):
        v = ws.cell(r, 1).value
        if v and str(v).strip().lower() == "tariff name":
            return r
    return None


def dno_id_from_sheet(title):
    """Sheet titles start with the MPAN distributor id, e.g. '12 - Greater...'."""
    m = re.match(r"\s*(\d{2})", title)
    return m.group(1) if m else title.strip()[:2]


def expand_llfc_list(raw):
    """
    Turn an LLFC cell into a list of individual LLFC strings.
    Handles comma lists and numeric ranges like '100-101' or '5-8'.
    Non-numeric codes (e.g. 'N01', 'D01', 'X10') are kept as-is.
    """
    if raw is None:
        return []
    text = str(raw).strip()
    if text == "":
        return []
    out = []
    for tok in re.split(r"[,/]", text):
        tok = tok.strip()
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", tok)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b and (b - a) <= 999:
                out.extend(str(n) for n in range(a, b + 1))
                continue
        # normalise a trailing '.0' from numeric cells (e.g. 201.0 -> '201')
        if re.fullmatch(r"\d+\.0", tok):
            tok = tok[:-2]
        out.append(tok)
    return out


def cell(ws, r, c):
    v = ws.cell(r, c).value
    if isinstance(v, str):
        v = v.strip()
        if v == "":
            return None
    return v


def num_or_blank(v):
    """Return the number as-is, or '' if not a number (never coerce)."""
    if v is None:
        return ""
    if isinstance(v, (int, float)):
        return v
    # some sheets store numbers as text; only convert if it cleanly parses
    s = str(v).replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return ""  # leave non-numeric (e.g. notes) blank rather than guess


def extract(path):
    wb = openpyxl.load_workbook(path, data_only=True)
    rows = []
    band_dump = []

    for ws in wb.worksheets:
        dno_id = dno_id_from_sheet(ws.title)
        hdr = find_header_row(ws)
        if hdr is None:
            print(f"  ⚠️  {ws.title}: no 'Tariff name' header found — skipped.")
            continue

        # --- dump the time-band block (everything above the header) ---
        band_dump.append(f"\n{'='*70}\nDNO {dno_id}  —  {ws.title}\n{'='*70}")
        for r in range(1, hdr):
            line = []
            for c in range(1, 7):
                v = cell(ws, r, c)
                if v is not None:
                    line.append(f"[c{c}] {str(v)}")
            if line:
                band_dump.append("  " + "  ".join(line).replace("\n", " / "))

        # --- extract tariff rows ---
        r = hdr + 1
        blank_streak = 0
        while r <= ws.max_row:
            name = cell(ws, r, COL["tariff_name"])
            red = cell(ws, r, COL["red_p_kwh"])
            if name is None and red is None:
                blank_streak += 1
                if blank_streak >= 5:
                    break          # end of table
                r += 1
                continue
            blank_streak = 0

            # Skip note/section rows that have a label but no numeric red rate.
            red_num = num_or_blank(red)
            if name and red_num == "":
                r += 1
                continue

            open_llfc_raw = cell(ws, r, COL["open_llfc"])
            llfcs = expand_llfc_list(open_llfc_raw)

            base = {
                "dno_id": dno_id,
                "tariff_name": name or "",
                "open_llfc_raw": "" if open_llfc_raw is None else str(open_llfc_raw),
                "pcs": "" if cell(ws, r, COL["pcs"]) is None else str(cell(ws, r, COL["pcs"])),
                "red_p_kwh": num_or_blank(red),
                "amber_p_kwh": num_or_blank(cell(ws, r, COL["amber_p_kwh"])),
                "green_p_kwh": num_or_blank(cell(ws, r, COL["green_p_kwh"])),
                "fixed_p_mpan_day": num_or_blank(cell(ws, r, COL["fixed_p_mpan_day"])),
                "capacity_p_kva_day": num_or_blank(cell(ws, r, COL["capacity_p_kva_day"])),
                "exceeded_cap_p_kva_day": num_or_blank(cell(ws, r, COL["exceeded_cap_p_kva_day"])),
                "reactive_p_kvarh": num_or_blank(cell(ws, r, COL["reactive_p_kvarh"])),
            }

            # one output row per individual LLFC (so lookup is exact);
            # if no LLFC parsed, still emit one row with blank llfc.
            if llfcs:
                for code in llfcs:
                    row = dict(base)
                    row["llfc"] = code
                    rows.append(row)
            else:
                row = dict(base)
                row["llfc"] = ""
                rows.append(row)
            r += 1

    return rows, band_dump


def main():
    if len(sys.argv) < 2:
        print('Usage: python extract_duos_tariffs.py "<statement.xlsx>"')
        sys.exit(1)
    path = sys.argv[1]
    print(f"Extracting from: {path}")
    rows, band_dump = extract(path)

    fields = ["dno_id", "llfc", "tariff_name", "open_llfc_raw", "pcs",
              "red_p_kwh", "amber_p_kwh", "green_p_kwh",
              "fixed_p_mpan_day", "capacity_p_kva_day",
              "exceeded_cap_p_kva_day", "reactive_p_kvarh"]
    with open(OUT_TARIFFS, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    with open(OUT_BANDS, "w") as f:
        f.write("\n".join(band_dump))

    dnos = sorted({r["dno_id"] for r in rows})
    print(f"  Wrote {len(rows)} tariff-LLFC rows across {len(dnos)} DNOs -> {OUT_TARIFFS}")
    print(f"  DNOs: {', '.join(dnos)}")
    print(f"  Band-block text dumped -> {OUT_BANDS} (review before trusting band windows)")


if __name__ == "__main__":
    main()
