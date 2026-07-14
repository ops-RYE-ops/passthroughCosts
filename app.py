"""
app.py  —  PPA Non-Commodity Modeller (Streamlit front-end)
================================================================
A browser UI over the SAME Python engine (ppa_modeller.py). All numbers
are computed by the engine functions — Streamlit only handles upload,
display and download. The calculations are identical to running the CLI.

Run locally:
    pip install -r requirements.txt
    streamlit run app.py
================================================================
"""

import io
import pandas as pd
import numpy as np
import streamlit as st

import dno_rates as R
from ppa_modeller import (
    load_duos_tariffs, process_site_df, build_tariff_structures,
    profile_shape_note, _norm_llfc, _to_float,
)

# ----------------------------------------------------------------------
# Register header normalisation
# ----------------------------------------------------------------------
def _canon_sites_columns(df):
    """Normalise register headers so any reasonable export (Retool/ECOES
    labels, snake_case, etc.) maps onto the engine's canonical keys.

    The engine looks up exact keys (site_id, dno_id, agreed_capacity_kVA,
    gsp_group, …). Exports often carry human-friendly labels ("Site ID",
    "Dno ID", "Agreed capacity k va"). Without this, every row resolves to
    an empty site_id and gets skipped -> "not in sites.csv".
    """
    alias = {
        "site id": "site_id", "siteid": "site_id", "mpan": "site_id",
        "organisation": "organisation", "org": "organisation",
        "site name": "site_name",
        "postcode": "postcode",
        "dno id": "dno_id", "dno": "dno_id", "distributor id": "dno_id",
        "llfc": "llfc",
        "agreed capacity kva": "agreed_capacity_kVA",
        "agreed capacity k va": "agreed_capacity_kVA",
        "agreed capacity": "agreed_capacity_kVA",
        "capacity kva": "agreed_capacity_kVA",
        "gsp group": "gsp_group", "gsp": "gsp_group",
    }

    def norm(c):
        key = " ".join(str(c).strip().lower().replace("_", " ").split())
        return alias.get(key, key.replace(" ", "_"))

    return df.rename(columns={c: norm(c) for c in df.columns})


# ----------------------------------------------------------------------
# Page + RYE dark theme
# ----------------------------------------------------------------------
st.set_page_config(page_title="RYE · PPA Non-Commodity Modeller",
                   page_icon="⚡", layout="wide")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&family=Geist+Mono:wght@400;500;600&display=swap');
:root { --green:#0cce6b; --amber:#f5a623; --red:#ee0000; }
.stApp { background:#000; color:#ededed;
    font-family:'Geist',ui-sans-serif,system-ui,sans-serif; }
h1,h2,h3 { letter-spacing:-0.02em; font-weight:600; }
[data-testid="stMetricValue"] { font-family:'Geist Mono',monospace;
    font-variant-numeric:tabular-nums; letter-spacing:-0.035em; }
.stDataFrame, .stDataEditor { font-family:'Geist Mono',monospace; }
section[data-testid="stSidebar"] { background:#0a0a0a; border-right:1px solid #1f1f1f; }
.block-container { padding-top:2rem; }
.rye-label { font-family:'Geist Mono',monospace; font-size:10px; font-weight:600;
    text-transform:uppercase; letter-spacing:0.05em; color:#7a7a7a; }
.rye-card { background:#0a0a0a; border:1px solid #1f1f1f; border-radius:8px;
    padding:16px 18px; }
</style>
""", unsafe_allow_html=True)

st.markdown("# ⚡ PPA Non-Commodity Modeller")
st.markdown("<span class='rye-label'>RYE · sleeved baseline PPA · DUoS + non-commodity cost engine</span>",
            unsafe_allow_html=True)
st.write("")

# ----------------------------------------------------------------------
# Load the verbatim DUoS tariff table (cached)
# ----------------------------------------------------------------------
@st.cache_data
def _tariffs():
    return load_duos_tariffs()

tariffs = _tariffs()
if not tariffs:
    st.error("duos_tariffs.csv not found. Run `python extract_duos_tariffs.py "
             "\"<statement>.xlsx\"` to build it, then reload.")
    st.stop()

# ----------------------------------------------------------------------
# Sidebar: commodity & GB component overrides for this run
# ----------------------------------------------------------------------
with st.sidebar:
    st.markdown("### Run assumptions")
    st.caption("These override dno_rates.py for this session only.")
    R.COMMODITY_BASE_PENCE = st.number_input(
        "Commodity baseload (p/kWh)", value=float(R.COMMODITY_BASE_PENCE), step=0.25)

    st.markdown("**Flat levies (p/kWh)**")
    # Iterate the actual GB_COMPONENTS keys so the sidebar never drifts from the
    # rate table (the levy stack was split from a "FiT & Others" catch-all into
    # its real constituents — a hardcoded name list broke on that change).
    for name, comp in R.GB_COMPONENTS.items():
        cur = 0.0 if comp["rate"] is None else float(comp["rate"])
        comp["rate"] = st.number_input(name, value=cur, step=0.01, key=f"gb_{name}",
                                       format="%.4f")

    st.markdown("**BSUoS — seasonal (p/kWh)**")
    R.BSUOS_CONFIG["summer_p_kwh"] = st.number_input(
        "BSUoS summer (Apr–Sep)", value=float(R.BSUOS_CONFIG["summer_p_kwh"]),
        step=0.01, format="%.4f")
    R.BSUOS_CONFIG["winter_p_kwh"] = st.number_input(
        "BSUoS winter (Oct–Mar)", value=float(R.BSUOS_CONFIG["winter_p_kwh"]),
        step=0.01, format="%.4f")

    st.markdown("**Capacity Market** (estimated)")
    st.caption("CM = peak (wkday 16–19, Nov–Feb) × WAF × levy. Levy is derived "
               "from published EMRS figures; the interim default uses the latest "
               "fully-published delivery year until 2026/27 publishes (~end Jul).")
    _cm_default = float(R.CM_CONFIG.get("levy_rate_per_mwh") or 0.0)
    cm_levy = st.number_input("CM levy rate (£/MWh, estimated)",
                              value=_cm_default, step=1.0)
    R.CM_CONFIG["levy_rate_per_mwh"] = cm_levy if cm_levy > 0 else None
    R.CM_CONFIG["waf"] = st.number_input("CM WAF", value=float(R.CM_CONFIG["waf"]),
                                         step=0.01, format="%.3f")

    st.markdown("**TNUoS**")
    st.caption("Residual auto-derived from each site's DUoS tariff (£/site/annum). "
               "Locational (£/kW × agreed kW) needs the site's GSP group mapped to a "
               "zone in GSP_TO_TNUOS_ZONE (dno_rates.py) — unmapped sites are excluded, "
               "not guessed.")

# ----------------------------------------------------------------------
# Step 1: site register (editable)
# ----------------------------------------------------------------------
st.markdown("### 1 · Site register")
st.caption("Edit inline or upload a sites.csv. site_id must match the HH filename "
           "(without .csv). DNO id = MPAN distributor id (e.g. London = 12).")

up_sites = st.file_uploader("Upload sites.csv (optional)", type=["csv"], key="sites_up")
if up_sites is not None:
    sites_df = pd.read_csv(up_sites, dtype=str)
else:
    try:
        sites_df = pd.read_csv("sites.csv", dtype=str)
    except FileNotFoundError:
        sites_df = pd.DataFrame(columns=["site_id", "site_name", "postcode",
                                         "dno_id", "llfc", "agreed_capacity_kVA"])

sites_df = st.data_editor(sites_df, num_rows="dynamic", use_container_width=True,
                          key="sites_editor")

# build meta lookup from the (possibly edited) register
def _meta_lookup(df):
    out = {}
    for _, row in df.iterrows():
        sid = str(row.get("site_id", "")).strip()
        if not sid or sid.lower() == "nan":
            continue
        out[sid] = {
            "organisation": str(row.get("organisation", "") or "").strip(),
            "site_name": str(row.get("site_name", "") or "").strip(),
            "postcode": str(row.get("postcode", "") or "").strip().upper(),
            "dno_id": str(row.get("dno_id", "") or "").strip().replace(".0", ""),
            "llfc": _norm_llfc(row.get("llfc", "")),
            "agreed_capacity_kVA": _to_float(row.get("agreed_capacity_kVA")),
            "gsp_group": str(row.get("gsp_group", "") or "").strip(),
        }
    return out

# Normalise Retool/ECOES-style headers onto canonical keys before lookup.
sites_df = _canon_sites_columns(sites_df)
sites = _meta_lookup(sites_df)

# ----------------------------------------------------------------------
# Step 2: upload HH data
# ----------------------------------------------------------------------
st.markdown("### 2 · Half-hourly data")
st.caption("Upload HH exports in any supported format — already-converted "
           "(timestamp, load) **or** raw supplier 'wide' exports (.xlsx/.csv). "
           "The app detects the format and converts automatically.")
hh_files = st.file_uploader("Upload HH exports", type=["csv", "xlsx", "xls"],
                            accept_multiple_files=True, key="hh_up")

if not hh_files:
    st.info("Upload at least one HH file to run the model.")
    st.stop()

# ----------------------------------------------------------------------
# Detect format + convert each upload (via shared hh_loader), then run engine.
# A status panel shows what was detected so conversion is transparent, not silent.
# A single supplier file can contain multiple meters -> each becomes a site.
# ----------------------------------------------------------------------
import contextlib
import hh_loader as H

st.markdown("**Upload status**")
site_inputs = []     # (site_id, long_df_for_site)
for f in hh_files:
    fname = f.name.rsplit(".", 1)[0]
    try:
        long_df, meta = H.load_hh(f)
    except H.UnknownHHFormat as e:
        st.error(f"**{f.name}** — unrecognised format, skipped. {e}")
        continue

    fmt = meta["source_format"]
    meters = meta.get("meter_ids") or []
    note = (f"✅ **{f.name}** — detected *{fmt}*, {meta['days']} days, "
            f"{meta['total_kWh']:,.0f} kWh"
            + (f", meter(s): {', '.join(meters)}" if meters else ""))
    st.markdown(note)
    if not meta["cm_covered"]:
        st.markdown("&nbsp;&nbsp;⚠️ HH data doesn't span Nov–Feb — Capacity Market "
                    "will understate (use a full year).")
    if meta["zero_days"]:
        st.markdown(f"&nbsp;&nbsp;⚠️ {len(meta['zero_days'])} fully-zero day(s) "
                    f"(possible missing data): {', '.join(meta['zero_days'][:6])}"
                    + (" …" if len(meta['zero_days']) > 6 else ""))

    # Split by meter if the file carried a meter_id column; else use filename.
    if "meter_id" in long_df.columns and meters:
        for mid in meters:
            sub = long_df[long_df["meter_id"] == mid][["timestamp", "load"]].copy()
            site_inputs.append((mid, sub))
    else:
        site_inputs.append((fname, long_df[["timestamp", "load"]].copy()))

st.divider()

# ----------------------------------------------------------------------
# Run the engine (identical functions to the CLI)
# ----------------------------------------------------------------------
results, warnings_log, port_rows = [], [], []
for site_id, df_raw in site_inputs:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = process_site_df(site_id, df_raw, sites.get(site_id), tariffs)
    for line in buf.getvalue().splitlines():
        if "⚠️" in line:
            warnings_log.append(line.strip())
    if res is None:
        continue
    results.append(res)
    t = build_tariff_structures(res)
    port_rows.append({
        "organisation": res.get("organisation", ""),
        "site_id": res["site_id"], "site_name": res["site_name"],
        "dno": res["dno_id"], "llfc": res["llfc"], "tariff": res["tariff_name"],
        "days": res["days_analysed"],
        "eac_kWh": round(res["eac_kWh"], 0),
        "est_unit_p_kWh": round(res["base_unit_rate_p_kWh"], 2),
        "est_annual_cost_£": round(res["est_annual_cost_gbp"], 0),
        "red_%": round(res["red_pct"], 1), "amber_%": round(res["amber_pct"], 1),
        "green_%": round(res["green_pct"], 1),
        "fixed_Flat": round(t["fixed"]["Flat"], 2),
        "two_Peak": round(t["two_rate"]["Peak"], 2),
        "two_Off": round(t["two_rate"]["Off-peak"], 2),
        "tri_Red": round(t["tri_rate"]["Red"], 2),
        "tri_Amber": round(t["tri_rate"]["Amber"], 2),
        "tri_Green": round(t["tri_rate"]["Green"], 2),
        "profile": profile_shape_note(res),
    })

if warnings_log:
    with st.expander(f"⚠️ {len(warnings_log)} data/rate warning(s) — review", expanded=False):
        for w in warnings_log:
            st.markdown(f"<span style='color:#f5a623;font-family:Geist Mono;font-size:12px'>{w}</span>",
                        unsafe_allow_html=True)

if not results:
    st.warning("No sites processed. Check that HH filenames match site_ids in the register.")
    st.stop()

# ----------------------------------------------------------------------
# Step 3: results
# ----------------------------------------------------------------------
st.markdown("### 3 · Results")

# Organisation filter (only shown when >1 org present)
orgs = sorted({(r.get("organisation") or "—") for r in results})
if len(orgs) > 1:
    chosen = st.multiselect("Filter by organisation", orgs, default=orgs)
    results = [r for r in results if (r.get("organisation") or "—") in chosen]
    port_rows = [p for p in port_rows if (p.get("organisation") or "—") in chosen]
    if not results:
        st.warning("No sites match the selected organisation(s).")
        st.stop()

def _tab_label(r):
    org = r.get("organisation")
    head = f"{org} · " if org else ""
    return f"{head}{r['site_id']} · {r['site_name'] or r['dno_name']}"

tab_names = [_tab_label(r) for r in results]
tabs = st.tabs(tab_names + ["📊 Portfolio"])

BAND_COLORS = {"Red": "#ee0000", "Amber": "#f5a623", "Green": "#0cce6b"}

for tab, res in zip(tabs[:-1], results):
    with tab:
        eac = res["eac_kWh"]
        est_unit = res["base_unit_rate_p_kWh"]
        est_annual = res["est_annual_cost_gbp"]

        # ---- Headline KPIs: days analysed first, then EAC, est unit rate,
        #      estimated ANNUAL cost (5-yr term stays internal — annual is the
        #      figure stakeholders compare on) ----
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Days analysed", f"{res['days_analysed']}")
        c2.metric("EAC", f"{eac:,.0f} kWh")
        c3.metric("Est. unit rate", f"{est_unit:.2f} p/kWh")
        c4.metric("Est. annual cost",
                  ("—" if pd.isna(est_annual) else f"£{est_annual:,.0f}"))

        st.markdown(f"<span class='rye-label'>DNO {res['dno_id']} · {res['dno_name']} · "
                    f"LLFC {res['llfc']} · {res['tariff_name']}</span>",
                    unsafe_allow_html=True)
        st.write("")

        # ---- Cost breakdown — moved up: the detail is the headline story ----
        st.markdown("**Cost breakdown — how the unit rate is built**")
        stack = res.get("cost_stack", [])
        stack_df = pd.DataFrame([{
            "Component": s["component"],
            "p/kWh": (None if pd.isna(s["p_per_kWh"]) else round(s["p_per_kWh"], 4)),
            "£/year": (None if pd.isna(s["gbp_per_year"]) else round(s["gbp_per_year"], 0)),
        } for s in stack])
        st.dataframe(stack_df, use_container_width=True, hide_index=True)
        if res.get("cm_estimated"):
            st.caption("⚠️ Capacity Market is an estimate (supplier-quoted levy). "
                       "TNUoS rows show £0 / blank where the tariff is non-final demand "
                       "or the GSP zone isn't mapped.")
        with st.expander("What each line means"):
            for s in stack:
                st.markdown(
                    f"<b>{s['component']}</b><br>"
                    f"<span style='color:#a1a1a1;font-size:12px'>{s['what']}</span>",
                    unsafe_allow_html=True)

        st.write("")
        left, right = st.columns([1, 1])
        with left:
            st.markdown("**Volume by band**")
            band_df = pd.DataFrame({
                "Band": ["Red", "Amber", "Green"],
                "%": [res["red_pct"], res["amber_pct"], res["green_pct"]],
            })
            st.bar_chart(band_df.set_index("Band"), color="#0070f3", height=220)
            st.markdown(f"<span class='rye-label'>Load-shape note</span>",
                        unsafe_allow_html=True)
            st.markdown(f"<div class='rye-card'>{profile_shape_note(res)}</div>",
                        unsafe_allow_html=True)

        with right:
            # ---- Benchmark: true cost per structure vs the supplier's quote ----
            st.markdown("**Non-commodity benchmark — true cost vs supplier quote**")
            st.caption("All structures recover the SAME true cost on this profile — "
                       "they're one cost re-expressed, not options to pick the cheapest. "
                       "Enter the supplier's quoted rate per structure to reveal the "
                       "implied premium (their margin + shape-risk).")
            t = build_tariff_structures(res)
            # per-structure annual volume for the £/yr premium
            rp, ap, gp = res["red_pct"], res["amber_pct"], res["green_pct"]
            rows_spec = [
                ("Fixed (flat)",     t["fixed"]["Flat"],        eac),
                ("Two-rate peak",    t["two_rate"]["Peak"],     (rp + ap) / 100.0 * eac),
                ("Two-rate off-peak", t["two_rate"]["Off-peak"], gp / 100.0 * eac),
                ("Tri Red",          t["tri_rate"]["Red"],      rp / 100.0 * eac),
                ("Tri Amber",        t["tri_rate"]["Amber"],    ap / 100.0 * eac),
                ("Tri Green",        t["tri_rate"]["Green"],    gp / 100.0 * eac),
            ]
            bench_in = pd.DataFrame({
                "Structure": [r[0] for r in rows_spec],
                "True cost p/kWh": [round(r[1], 2) for r in rows_spec],
                "Supplier quote p/kWh": [None] * len(rows_spec),
            })
            edited = st.data_editor(
                bench_in,
                hide_index=True, use_container_width=True,
                disabled=["Structure", "True cost p/kWh"],
                column_config={
                    "Supplier quote p/kWh": st.column_config.NumberColumn(
                        format="%.2f", help="Enter the supplier's quoted rate for this line"),
                },
                key=f"bench_{res['site_id']}",
            )
            vols = pd.Series([r[2] for r in rows_spec])
            quote = pd.to_numeric(edited["Supplier quote p/kWh"], errors="coerce")
            premium_p = quote - edited["True cost p/kWh"]
            out = pd.DataFrame({
                "Structure": edited["Structure"],
                "True p/kWh": edited["True cost p/kWh"],
                "Quote p/kWh": quote.round(2),
                "Premium p/kWh": premium_p.round(2),
                "Premium £/yr": (premium_p * vols / 100.0).round(0),
            })
            st.dataframe(out, use_container_width=True, hide_index=True)
            if quote.notna().any():
                st.caption("A wider premium on Fixed than on passthrough is normal — "
                           "that gap is the price of certainty the supplier is charging "
                           "for taking your shape/volume risk.")

        # downloads for client-report handoff
        st.markdown("**Export**")
        summary = pd.DataFrame([{k: v for k, v in res.items()
                                 if not k.startswith("_") and k != "cost_stack"}])
        d1, d2 = st.columns(2)
        d1.download_button("⬇ Site summary CSV", summary.to_csv(index=False),
                           f"{res['site_id']}_summary.csv", "text/csv",
                           key=f"sum_{res['site_id']}")
        d2.download_button("⬇ Half-hourly detail CSV", res["_detail"].to_csv(index=False),
                           f"{res['site_id']}_detail.csv", "text/csv",
                           key=f"det_{res['site_id']}")

with tabs[-1]:
    port = pd.DataFrame(port_rows)
    st.dataframe(port, use_container_width=True, hide_index=True)
    st.download_button("⬇ Portfolio comparison CSV", port.to_csv(index=False),
                       "portfolio_comparison.csv", "text/csv", key="port_dl")

    # Weekday average load profiles (48 slots + band) for the client dashboard.
    prof_rows = []
    for res in results:
        for pr in res.get("_profile48", []):
            prof_rows.append({"organisation": res.get("organisation", ""),
                              "site_id": res["site_id"], "site_name": res["site_name"],
                              "slot": pr["slot"], "hhmm": pr["hhmm"],
                              "avg_weekday_kwh": pr["avg_weekday_kwh"], "band": pr["band"]})
    if prof_rows:
        st.download_button("⬇ Load profiles CSV (for client dashboard)",
                           pd.DataFrame(prof_rows).to_csv(index=False),
                           "portfolio_profiles.csv", "text/csv", key="prof_dl")
    st.caption("Hand these CSVs to the Client Dashboard Builder (or Claude/Gemini) "
               "to draft a client-facing report from verified figures.")
