"""
convert_supplier_hh.py  —  CLI wrapper around hh_loader
================================================================
Converts a supplier 'wide' HH export (or any format hh_loader supports) into
the engine's long format and writes <meter_id>.csv into the output folder.

The conversion logic lives in hh_loader.py so the script and the Streamlit
app behave identically (one source of truth). This script is for batch /
terminal use; the app does the same conversion automatically on upload.

USAGE
    python convert_supplier_hh.py "lpool elec to 23rd may 26 (1).xlsx"
    python convert_supplier_hh.py file.xlsx --out hh_data --sheet DataDownload
"""

import os
import argparse
import pandas as pd

import hh_loader as H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--out", default="hh_data")
    ap.add_argument("--sheet", default="DataDownload")
    args = ap.parse_args()

    print(f"Converting: {args.file}")
    try:
        long_df, meta = H.load_hh(args.file, sheet=args.sheet)
    except H.UnknownHHFormat as e:
        print(f"  ✗ {e}")
        return

    os.makedirs(args.out, exist_ok=True)
    print("=" * 64)
    print(f"Detected format: {meta['source_format']}")

    # write one file per meter (or a single file keyed by source name)
    if "meter_id" in long_df.columns and meta.get("meter_ids"):
        groups = [(mid, long_df[long_df["meter_id"] == mid]) for mid in meta["meter_ids"]]
    else:
        stem = os.path.splitext(os.path.basename(args.file))[0]
        groups = [(stem, long_df)]

    for mid, g in groups:
        out_path = os.path.join(args.out, f"{mid}.csv")
        g[["timestamp", "load"]].to_csv(out_path, index=False)
        total = g["load"].sum(skipna=True)
        ndays = pd.to_datetime(g["timestamp"]).dt.date.nunique()
        eac = (total / ndays) * 365 if ndays else 0
        print(f"Meter {mid} -> {out_path}")
        print(f"  {len(g):,} half-hours over {ndays} days  |  total {total:,.1f} kWh  "
              f"|  EAC ~{eac:,.0f} kWh")

    print(f"  CM peak window (Nov–Feb) covered: "
          f"{'yes' if meta['cm_covered'] else 'NO — CM will understate'}")
    if meta["zero_days"]:
        z = meta["zero_days"]
        print(f"  ⚠️  {len(z)} fully-zero day(s) (possible missing data): "
              f"{', '.join(z[:8])}{' …' if len(z) > 8 else ''}")
    print("=" * 64)
    print(f"Done. Files written to {args.out}/")


if __name__ == "__main__":
    main()
