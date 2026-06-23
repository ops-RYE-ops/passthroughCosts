"""
hh_loader.py  —  HH data format detection + conversion (single source of truth)
================================================================
Both the Streamlit app and the convert_supplier_hh.py script use this, so a
fix to a format quirk lands in one place.

Supported formats:
  - "long"          : already engine-ready (columns timestamp, load).
                      Includes GCP exports.
  - "supplier_wide" : 1 row/day, 48 period-ENDING value columns (00:30…24:00),
                      optionally followed by 48 Flag columns. (This client's
                      'DataDownload' layout.)
  - "unknown"       : anything else -> FAILS SAFELY (raises), never guesses.

Public API:
  detect_format(df) -> "long" | "supplier_wide" | "unknown"
  convert_supplier_wide(df) -> (long_df, meta)
  load_hh(source, sheet="DataDownload") -> (long_df, meta)
      source may be a path (.csv/.xlsx) or a pandas DataFrame.
      long_df has columns timestamp (datetime), load (float).
      meta: {source_format, meter_ids, days, total_kWh, zero_days, cm_covered}

No consumption value is ever altered — only reshaped and timestamped.
================================================================
"""

import datetime as dt
import pandas as pd
import numpy as np

HALF_HOUR = dt.timedelta(minutes=30)
N_PERIODS = 48


class UnknownHHFormat(ValueError):
    """Raised when a file matches no known HH layout — fail safe, don't guess."""


# ----------------------------------------------------------------------
# Detection
# ----------------------------------------------------------------------
def _cols_lower(df):
    return {str(c).strip().lower() for c in df.columns}


def detect_format(df):
    cols = _cols_lower(df)
    # long: has timestamp + load (or close synonyms)
    if {"timestamp", "load"} <= cols:
        return "long"
    if {"timestamp"} <= cols and ({"kwh", "consumption", "value"} & cols):
        return "long"
    # supplier wide: a Date column + a long run of time-like / period columns
    has_date = any(c in cols for c in ("date", "settlement date", "day"))
    has_meter = any("meter" in c for c in cols)
    # count columns that look like half-hour period headers
    period_like = 0
    for c in df.columns:
        if isinstance(c, dt.time):
            period_like += 1
        elif isinstance(c, str) and _looks_like_hhmm(c):
            period_like += 1
    if (has_date or has_meter) and period_like >= 20:
        return "supplier_wide"
    return "unknown"


def _looks_like_hhmm(s):
    s = str(s).strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            dt.datetime.strptime(s, fmt)
            return True
        except ValueError:
            continue
    return False


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _as_date(v):
    # guard against pandas NaT / NaN first (NaT is a datetime subclass but
    # NaT.date() returns NaT, whose .year is a float -> downstream crash)
    if v is None or (isinstance(v, float) and np.isnan(v)) or pd.isna(v):
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(str(v).strip(), fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def _num(v):
    if isinstance(v, (int, float)) and not (isinstance(v, float) and np.isnan(v)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if s == "" or s.lower() == "nan":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _meta_from_long(long_df):
    months = set(pd.to_datetime(long_df["timestamp"]).dt.month)
    days_series = pd.to_datetime(long_df["timestamp"]).dt.date
    ndays = days_series.nunique()
    # fully-zero days
    tmp = long_df.copy()
    tmp["d"] = days_series
    zero_days = [str(d) for d, g in tmp.groupby("d")
                 if (g["load"].fillna(0) == 0).all()]
    return {
        "days": int(ndays),
        "total_kWh": float(long_df["load"].sum(skipna=True)),
        "zero_days": zero_days,
        "cm_covered": bool({11, 12, 1, 2} & months),
    }


# ----------------------------------------------------------------------
# Supplier wide -> long
# ----------------------------------------------------------------------
def _first_period_start(headers_for_value_cols):
    """Infer whether the period columns are period-STARTING (00:00 first) or
    period-ENDING (00:30 first). Returns 0 if the first header is 00:00
    (period-start: header IS the start time) else 1 (period-end: shift back
    one half-hour so the timestamp is the period start the engine bands on)."""
    h0 = headers_for_value_cols[0]
    if isinstance(h0, dt.time):
        return 0 if (h0.hour == 0 and h0.minute == 0) else 1
    if isinstance(h0, str):
        s = h0.strip()
        return 0 if s in ("00:00", "00:00:00") else 1
    return 1   # timedelta / unknown -> assume period-ending


def convert_supplier_wide(df):
    """df: raw supplier wide DataFrame. Returns (long_df, meta).

    - Site key: prefer an explicit MPAN column; else a generic 'meter' column;
      Account Number / Meter Serial Number are ignored as superfluous.
    - Value columns: the first 48 time-like period columns after Date,
      ignoring Flag columns.
    - Period basis auto-detected: period-START (00:00…23:30) vs period-END
      (00:30…24:00); timestamps are always emitted as period-START."""
    cols = list(df.columns)
    lower = [str(c).strip().lower() for c in cols]

    date_idx = next((i for i, c in enumerate(lower)
                     if c in ("date", "settlement date", "day")), None)
    if date_idx is None:
        raise UnknownHHFormat("supplier_wide: no Date column found")

    # Site identifier: MPAN is canonical. Fall back to a generic meter column,
    # but NEVER use 'meter serial number' (MSN) or 'account number' as the key.
    mpan_idx = next((i for i, c in enumerate(lower)
                     if c == "mpan" or "mpan" in c.replace(" ", "")), None)
    if mpan_idx is None:
        mpan_idx = next((i for i, c in enumerate(lower)
                         if "meter" in c and "serial" not in c), None)
    id_idx = mpan_idx   # may be None -> falls back to 'unknown'

    value_idxs = []
    for i, c in enumerate(cols):
        if i <= date_idx:
            continue
        if isinstance(c, dt.time) or (isinstance(c, str) and _looks_like_hhmm(c)) \
                or isinstance(c, dt.timedelta):   # 24:00 stored as 1-day timedelta
            value_idxs.append(i)
        if len(value_idxs) >= N_PERIODS:
            break
    if len(value_idxs) < N_PERIODS:
        raise UnknownHHFormat(
            f"supplier_wide: found only {len(value_idxs)} period columns, expected {N_PERIODS}")

    # offset = 0 for period-starting layouts, 1 for period-ending
    offset = _first_period_start([cols[i] for i in value_idxs])

    records = []   # (meter_id, timestamp, load)
    for _, row in df.iterrows():
        day = _as_date(row.iloc[date_idx])
        if day is None:
            continue
        if id_idx is not None and pd.notna(row.iloc[id_idx]):
            mpan = str(row.iloc[id_idx]).split(".")[0]
        else:
            mpan = "unknown"
        start = dt.datetime(day.year, day.month, day.day)
        for k, ci in enumerate(value_idxs):
            ts = start + (k - offset) * HALF_HOUR   # period-end -> shift back
            records.append((mpan, ts, _num(row.iloc[ci])))

    if not records:
        raise UnknownHHFormat("supplier_wide: no data rows parsed")

    long_df = pd.DataFrame(records, columns=["meter_id", "timestamp", "load"])
    long_df = long_df.sort_values(["meter_id", "timestamp"]).reset_index(drop=True)
    long_df["timestamp"] = pd.to_datetime(long_df["timestamp"])

    meta = _meta_from_long(long_df)
    meta["meter_ids"] = sorted(long_df["meter_id"].unique().tolist())
    meta["source_format"] = "supplier_wide"
    return long_df, meta


# ----------------------------------------------------------------------
# Top-level loader
# ----------------------------------------------------------------------
def _read_any(source, sheet):
    if isinstance(source, pd.DataFrame):
        return source
    name = getattr(source, "name", str(source))
    if str(name).lower().endswith((".xlsx", ".xls")):
        xls = pd.ExcelFile(source)
        use = sheet if sheet in xls.sheet_names else xls.sheet_names[0]
        return xls.parse(use)
    return pd.read_csv(source)


def load_hh(source, sheet="DataDownload"):
    """Detect format and return (long_df, meta). long_df: timestamp, load
    (+ meter_id if the source carried multiple meters)."""
    df = _read_any(source, sheet)
    fmt = detect_format(df)

    if fmt == "long":
        out = df.rename(columns={c: str(c).strip().lower() for c in df.columns})
        # normalise a kwh/consumption/value column to 'load'
        if "load" not in out.columns:
            for alt in ("kwh", "consumption", "value"):
                if alt in out.columns:
                    out = out.rename(columns={alt: "load"})
                    break
        out["timestamp"] = pd.to_datetime(out["timestamp"])
        out["load"] = pd.to_numeric(out["load"], errors="coerce")
        out = out[["timestamp", "load"]].sort_values("timestamp").reset_index(drop=True)
        meta = _meta_from_long(out)
        meta["source_format"] = "long"
        meta["meter_ids"] = []
        return out, meta

    if fmt == "supplier_wide":
        return convert_supplier_wide(df)

    raise UnknownHHFormat(
        "Unrecognised HH layout. Expected either long format (columns "
        "'timestamp' + 'load') or a supplier wide export (Date column + 48 "
        "half-hourly period columns). Add a new format to hh_loader.py to support it.")
