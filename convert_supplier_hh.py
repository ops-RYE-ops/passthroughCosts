"""
convert_supplier_hh.py  —  supplier 'wide' HH export -> engine 'long' format
================================================================
Client/supplier HH exports often come "wide": one row per day, with the 48
half-hourly readings spread across columns (period-ENDING times 00:30 …
24:00), frequently followed by 48 data-quality "Flag" columns.

The engine wants "long": one row per half-hour, columns: timestamp, load.

This converter:
  - reads the supplier sheet (default 'DataDownload'),
  - takes ONLY the 48 value columns (positions 2..49 in this layout:
    00:30 … 23:30, then 24:00 stored as a 1-day timedelta) — NOT the Flags,
  - emits a period-START timestamp for each reading (a 00:30 reading is the
    00:00–00:30 period -> timestamp 00:00), which matches how the engine
    bands half-hours,
  - writes <meter_id>.csv ready to drop in hh_data/,
  - reports totals and flags fully-zero days (possible missing data).

NO consumption value is altered — readings are copied verbatim; only the
shape and the timestamp are derived.

USAGE
    python convert_supplier_hh.py "lpool elec to 23rd may 26 (1).xlsx"
    # optional: output dir and sheet name
    python convert_supplier_hh.py file.xlsx --out hh_data --sheet DataDownload
"""

import sys
import os
import csv
import argparse
import datetime as dt
import warnings
import openpyxl

warnings.filterwarnings("ignore")

# In this supplier layout: col0=Meter Id, col1=Date, cols 2..49 = the 48
# half-hour values (00:30 … 24:00), col50 blank, then Flag columns.
FIRST_VALUE_COL = 2
N_PERIODS = 48
HALF_HOUR = dt.timedelta(minutes=30)


def _as_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    # try parse common string forms
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(str(v).strip(), fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def convert(path, sheet, out_dir):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet] if sheet in wb.sheetnames else wb.worksheets[0]

    rows = list(ws.iter_rows(min_row=2, values_only=True))
    by_meter = {}          # meter_id -> list of (timestamp, load)
    zero_days = {}         # meter_id -> [dates fully zero]
    total_cells = 0

    for r in rows:
        meter = r[0]
        day = _as_date(r[1])
        if meter is None or day is None:
            continue
        meter_id = str(meter).split(".")[0]   # 1300035386213.0 -> '1300035386213'
        vals = r[FIRST_VALUE_COL:FIRST_VALUE_COL + N_PERIODS]
        if len(vals) < N_PERIODS:
            vals = list(vals) + [None] * (N_PERIODS - len(vals))

        # period START for reading k = midnight + k*30min
        start = dt.datetime(day.year, day.month, day.day)
        day_vals = []
        for k in range(N_PERIODS):
            v = vals[k]
            ts = start + k * HALF_HOUR
            load = float(v) if isinstance(v, (int, float)) else (
                float(v) if (v not in (None, "") and str(v).replace(".", "", 1)
                             .replace("-", "", 1).isdigit()) else None)
            day_vals.append((ts, load))
            if load is not None:
                total_cells += 1

        by_meter.setdefault(meter_id, []).extend(day_vals)
        if all((lv == 0 or lv is None) for _, lv in day_vals):
            zero_days.setdefault(meter_id, []).append(day)

    os.makedirs(out_dir, exist_ok=True)
    written = []
    for meter_id, recs in by_meter.items():
        recs.sort(key=lambda x: x[0])
        out_path = os.path.join(out_dir, f"{meter_id}.csv")
        with open(out_path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["timestamp", "load"])
            for ts, load in recs:
                w.writerow([ts.strftime("%Y-%m-%d %H:%M:%S"),
                            "" if load is None else load])
        total = sum(lv for _, lv in recs if lv is not None)
        ndays = len({ts.date() for ts, _ in recs})
        eac = (total / ndays) * 365 if ndays else 0
        months = {ts.month for ts, _ in recs}
        cm_ok = bool({11, 12, 1, 2} & months)
        written.append((meter_id, out_path, len(recs), total, ndays, eac,
                        cm_ok, zero_days.get(meter_id, [])))
    return written


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--out", default="hh_data")
    ap.add_argument("--sheet", default="DataDownload")
    args = ap.parse_args()

    print(f"Converting: {args.file}")
    written = convert(args.file, args.sheet, args.out)
    print("=" * 64)
    for (mid, path, nrec, total, ndays, eac, cm_ok, zeros) in written:
        print(f"Meter {mid} -> {path}")
        print(f"  {nrec:,} half-hours over {ndays} days  |  total {total:,.1f} kWh  "
              f"|  EAC ~{eac:,.0f} kWh")
        print(f"  CM peak window (Nov–Feb) covered: {'yes' if cm_ok else 'NO — CM will understate'}")
        if zeros:
            print(f"  ⚠️  {len(zeros)} fully-zero day(s) (possible missing data): "
                  f"{', '.join(str(d) for d in zeros[:8])}"
                  f"{' …' if len(zeros) > 8 else ''}")
    print("=" * 64)
    print(f"Done. Drop the CSV(s) into hh_data/ (or they're already there if --out hh_data).")


if __name__ == "__main__":
    main()
