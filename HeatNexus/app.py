"""Streamlit interface for HeatNexus."""

from dataclasses import asdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from heatnexus import (
    EPS, FIELDS, MAX_STREAMS, Economics, Pump, compare_cases, composite_curve,
    investment_uncertainty, parse_streams, screen_pump, target_network,
)

DATA = Path(__file__).resolve().parent / "data"
TEAL, ORANGE, NAVY = "#087C71", "#C35327", "#315C82"
OPTIONS = ["Fictional process plant", "Published four-stream benchmark", "Upload a CSV"]

st.set_page_config(page_title="HeatNexus | Industrial Heat Integration", layout="wide")
st.title("HeatNexus")
st.markdown("**Industrial heat integration, waste heat recovery and techno-economic optimisation**")

with st.sidebar:
    st.header("Study inputs")
    dataset = st.selectbox("Stream dataset", OPTIONS)
    st.download_button("Download example CSV", (DATA / "demo.csv").read_bytes(),
                       file_name="heatnexus_streams.csv", mime="text/csv")
    st.caption("All temperatures use °C. Heat duties use kW and heat capacity flows use kW/K.")
    st.caption("Use fictional or cleared stream data in public studies.")

if dataset == OPTIONS[2]:
    upload = st.file_uploader("Upload process streams", type="csv", help="Use the five columns in the example CSV.")
    if upload is None:
        st.info("Upload a stream CSV or select a built-in case to begin.")
        st.stop()
    blob = upload.getvalue()
    if len(blob) > 64_000:
        st.error("Upload a CSV under 64 kB.")
        st.stop()
else:
    filename = "demo.csv" if dataset == OPTIONS[0] else "benchmark.csv"
    blob = (DATA / filename).read_bytes()

dataset_key = sha256(dataset.encode() + blob).hexdigest()
try:
    source = pd.read_csv(BytesIO(blob), nrows=MAX_STREAMS + 1, dtype={"stream": str})
    source = source.loc[:, list(FIELDS)]
    for field in FIELDS[2:]:
        source[field] = pd.to_numeric(source[field], errors="raise").astype(float)
    if len(source) > MAX_STREAMS:
        raise ValueError(f"Use at most {MAX_STREAMS} streams.")
except (ValueError, KeyError) as error:
    st.error(f"Unable to load this CSV. Check the example headers and numeric fields. {error}")
    st.stop()

if dataset == OPTIONS[1]:
    st.caption("Published benchmark • At 20 K, expected minimum utilities are 2,900 kW heating and 600 kW cooling.")
elif dataset == OPTIONS[0]:
    st.caption("Fictional demonstration • Recover heat from product, condensate and effluent streams.")

money_help = "Enter all prices and investments in the selected currency. Changing currency changes the label."
with st.form(f"study-{dataset_key}", border=False):
    st.subheader("Process streams")
    edited = st.data_editor(
        source, hide_index=True, num_rows="dynamic", width="stretch",
        column_config={
            "stream": st.column_config.TextColumn("Stream name", required=True, max_chars=60),
            "type": st.column_config.SelectboxColumn("Type", options=["hot", "cold"], required=True),
            "supply_c": st.column_config.NumberColumn("Supply (°C)", required=True),
            "target_c": st.column_config.NumberColumn("Target (°C)", required=True),
            "cp_kw_per_k": st.column_config.NumberColumn("Heat capacity flow (kW/K)", required=True),
        },
    )
    with st.expander("Heat integration and heat pump"):
        a, b, c = st.columns(3)
        delta = a.number_input("Minimum process approach (K)", 1.0, 100.0, 20.0, step=1.0)
        u = b.number_input("Overall heat transfer coefficient (kW/m²·K)", 0.01, 10.0, 0.65, step=0.05)
        ambient = c.number_input("Exergy reference temperature (°C)", -70.0, 100.0, 25.0)
        a, b, c = st.columns(3)
        capacity = a.number_input("Heat pump heating capacity (kW)", 0.0, 1e9, 150.0, step=25.0,
                                  help="Set to zero to disable the heat pump.")
        evap = b.number_input("Evaporating temperature (°C)", -80.0, 220.0, 48.0)
        cond = c.number_input("Condensing temperature (°C)", -70.0, 300.0, 124.0)
        a, b = st.columns(2)
        approach = a.number_input("Heat pump exchanger approach (K)", 1.0, 50.0, 5.0)
        fraction = b.slider("Fraction of Carnot heating COP", 0.10, 1.0, 0.55, step=0.01)

    with st.expander("Costs, emissions and uncertainty"):
        a, b, c = st.columns(3)
        currency = a.selectbox("Currency", ["EUR", "NGN", "GBP", "USD"], help=money_help)
        hours = b.number_input("Annual operating hours", 1, 8760, 6500)
        efficiency = c.slider("Boiler efficiency (%)", 10, 100, 86)
        fuel_price = a.number_input("Fuel price / MWh fuel", 0.0, 1e9, 55.0)
        power_price = b.number_input("Electricity price / MWh electricity", 0.0, 1e9, 100.0)
        cool_price = c.number_input("Cooling cost / MWh heat rejected", 0.0, 1e9, 4.0)
        fuel_factor = a.number_input("Fuel factor (tCO₂e/MWh fuel)", 0.0, 10.0, 0.202, format="%.3f")
        power_factor = b.number_input("Grid factor (tCO₂e/MWh electricity)", 0.0, 10.0, 0.300, format="%.3f")
        cool_factor = c.number_input("Cooling factor (tCO₂e/MWh heat rejected)", 0.0, 10.0, 0.012, format="%.3f")
        fixed = a.number_input("Fixed integration cost", 0.0, 1e12, 150000.0)
        area_cost = b.number_input("Exchanger cost / m²", 0.0, 1e9, 1800.0)
        pair_cost = c.number_input("Integration cost / active stream pair", 0.0, 1e12, 25000.0)
        pump_cost = a.number_input("Heat pump cost / kW nameplate heating", 0.0, 1e9, 750.0)
        maintenance = b.number_input("Annual maintenance (% of CAPEX)", 0.0, 100.0, 2.5)
        years = c.number_input("Study period (years)", 1, 60, 15)
        discount = a.number_input("Discount rate (%)", 0.0, 100.0, 8.0)
        prices = b.slider("Utility price variation (±%)", 0, 90, 25)
        capex_spread = c.slider("CAPEX variation (±%)", 0, 90, 30)
        hours_spread = a.slider("Operating hours variation (±%)", 0, 90, 15)
        st.caption("Default cost and emissions inputs are illustrative. Use a consistent fuel energy basis for boiler efficiency and fuel factors.")

    submitted = st.form_submit_button("Calculate", type="primary")

if submitted:
    st.session_state.pop("study_result", None)
    try:
        streams = parse_streams(edited.to_dict("records"))
        pump = Pump(capacity, evap, cond, approach, fraction)
        econ = Economics(
            currency=currency, hours=hours, fuel_price=fuel_price, power_price=power_price,
            cooling_price=cool_price, efficiency=efficiency / 100, fuel_factor=fuel_factor,
            power_factor=power_factor, cooling_factor=cool_factor, fixed_hen=fixed,
            area_cost=area_cost, pair_cost=pair_cost, pump_cost=pump_cost,
            maintenance=maintenance / 100, years=years, discount=discount / 100,
        )
        network = target_network(streams, delta, u, ambient, pump)
        hp = screen_pump(network, pump)
        cases = compare_cases(streams, network, hp, pump, econ)
        samples, uncertainty = investment_uncertainty(
            cases, econ, prices / 100, capex_spread / 100, hours_spread / 100,
        )
        sweep = []
        candidates = sorted({float(x) for x in (5, 10, 15, 20, 25, 30, 40, delta)})
        for candidate in candidates:
            trial = target_network(streams, candidate, u, ambient, pump)
            trial_hp = screen_pump(trial, pump)
            for row in compare_cases(streams, trial, trial_hp, pump, econ):
                if row["Option"] != "Utility-only baseline":
                    sweep.append({"Approach (K)": candidate, "Option": row["Option"],
                                  "Heating (kW)": row["Heating (kW)"], "Cooling (kW)": row["Cooling (kW)"],
                                  "Recovery (kW)": trial["recovery"], "Area (m²)": trial["area"], "NPV": row["NPV"]})
        metadata = {
            "dataset": dataset, "minimum_process_approach_k": delta, "u_kw_m2_k": u, "ambient_c": ambient,
            "pump": asdict(pump), "economics": asdict(econ),
            "uncertainty": {"price_spread_pct": prices, "capex_spread_pct": capex_spread,
                            "hours_spread_pct": hours_spread, "draws": 1200, "seed": 420},
        }
        st.session_state["study_result"] = (dataset_key, streams, network, hp, cases, samples, uncertainty, sweep, metadata)
    except ValueError as error:
        st.error(str(error))

result = st.session_state.get("study_result")
if result is None or result[0] != dataset_key:
    st.stop()

_, streams, network, hp, cases, samples, uncertainty, sweep, meta = result
currency = meta["economics"]["currency"]
delta = meta["minimum_process_approach_k"]


def chart(fig, x, y, **layout):
    fig.update_layout(
        xaxis_title=x, yaxis_title=y, height=350, margin=dict(l=8, r=14, t=18, b=12),
        legend=dict(orientation="h", y=1.12, x=0), **layout,
    )
    st.plotly_chart(fig, width="stretch")


def trace(x, y, name, color):
    return go.Scatter(x=x, y=y, name=name, mode="lines+markers", line=dict(color=color, width=3),
                      marker=dict(size=5))


def csv_bytes(records):
    table = pd.DataFrame(records)
    # Stream identifiers from uploaded files must remain text in spreadsheets.
    for field in ("stream", "Hot stream", "Cold stream"):
        if field in table:
            table[field] = table[field].map(
                lambda value: "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
            )
    return table.to_csv(index=False).encode("utf-8")


def show_table(records, digits=2):
    table = pd.DataFrame(records)
    st.dataframe(table.round(digits), hide_index=True, width="stretch")


st.divider()
st.header("Study results")
st.caption(f"{meta['dataset']} · {delta:g} K minimum process approach · {currency} · Last calculation")
a, b, c = st.columns(3)
a.metric("Direct heat recovery", f"{network['recovery']:,.1f} kW")
b.metric("Minimum heating", f"{network['heating']:,.1f} kW")
c.metric("Minimum cooling", f"{network['cooling']:,.1f} kW")

pinch_tab, hen_tab, pump_tab, investment_tab, export_tab = st.tabs(
    ["Pinch targets", "Exchanger matches", "Heat pump", "Investment & carbon", "Methods & export"]
)

intervals = [
    {"Upper shifted T (°C)": hi, "Lower shifted T (°C)": lo,
     "Hot CP (kW/K)": hot, "Cold CP (kW/K)": cold,
     "Net interval heat (kW)": (hi - lo) * (hot - cold),
     "Cascade in (kW)": network["cascade"][i], "Cascade out (kW)": network["cascade"][i + 1]}
    for i, (hi, lo, hot, cold) in enumerate(network["intervals"])
]
with pinch_tab:
    if network["pinches"]:
        show_table([
            {"Shifted pinch (°C)": t, "Hot side (°C)": t + delta / 2, "Cold side (°C)": t - delta / 2}
            for t in network["pinches"]
        ])
    else:
        st.caption("No interior zero in the corrected cascade. Check the utility targets and curve endpoints.")
    left, right = st.columns(2)
    with left:
        st.subheader("Composite curves")
        x_hot, y_hot = composite_curve(streams, "hot")
        x_cold, y_cold = composite_curve(streams, "cold", network["cooling"])
        chart(go.Figure([trace(x_hot, y_hot, "Hot composite", ORANGE),
                         trace(x_cold, y_cold, "Cold composite", NAVY)]),
              "Cumulative heat load (kW)", "Actual temperature (°C)")
    with right:
        st.subheader("Grand composite curve")
        chart(go.Figure(trace(network["cascade"], network["levels"], "Corrected cascade", TEAL)),
              "Residual heat flow (kW)", "Shifted temperature (°C)")
    with st.expander("Heat cascade table"):
        show_table(intervals)

with hen_tab:
    st.subheader("Direct exchanger allocation")
    if network["matches"]:
        a, b, c = st.columns(3)
        a.metric("Area estimate", f"{network['area']:,.1f} m²")
        b.metric("Active stream pairs", len(network["matches"]))
        c.metric("Thermal exergy destroyed",
                 f"{sum(row['Exergy destroyed (kW)'] for row in network['matches']):,.2f} kW")
        show_table(network["matches"], 4)
    else:
        st.info("The selected streams and minimum approach admit no direct process heat transfer.")
    st.caption("A maximum-recovery interval allocation with ideal branch splits. The area estimate sums the segment duties divided by U × LMTD.")

with pump_tab:
    st.subheader("Heat pump integration")
    st.write(hp["status"])
    a, b, c = st.columns(3)
    a.metric("Heating COP estimate", f"{hp['cop']:.2f}" if hp["cop"] else "Off")
    b.metric("Useful heat delivered", f"{hp['heating']:,.1f} kW")
    c.metric("Compressor power", f"{hp['electric']:,.1f} kW")
    show_table([{
        "Eligible residual source (kW)": hp["source"], "Eligible residual sink (kW)": hp["sink"],
        "Heat extracted (kW)": hp["recovered"],
    }])
    st.caption("The heat pump uses remaining hot and cold process duties after direct recovery. Temperature limits and nameplate capacity cap the useful output.")

with investment_tab:
    st.subheader("Annual operating cost and carbon")
    st.caption(f"Financial values are in {currency}. Savings, avoided emissions and NPV are relative to utility-only operation.")
    show_table(cases)
    if hp["heating"] > EPS:
        uplift = cases[2]["NPV"] - cases[1]["NPV"]
        extra_carbon = cases[2]["Avoided emissions (tCO₂e/yr)"] - cases[1]["Avoided emissions (tCO₂e/yr)"]
        st.write(f"Adding the heat pump changes NPV by **{currency} {uplift:+,.0f}** "
                 f"and annual avoided emissions by **{extra_carbon:+,.1f} tCO₂e**.")

    st.subheader("Minimum approach sweep")
    best = max(sweep, key=lambda row: row["NPV"])
    if best["NPV"] > EPS:
        st.write(f"Highest estimated NPV among the tested configurations is **{currency} {best['NPV']:,.0f}** "
                 f"for **{best['Option']}** at **{best['Approach (K)']:g} K**.")
    else:
        st.write("Utility-only operation has the highest or equal NPV across the approaches tested.")
    fig = go.Figure()
    for name, color in zip(samples, [TEAL, NAVY]):
        rows = [row for row in sweep if row["Option"] == name]
        fig.add_trace(trace([row["Approach (K)"] for row in rows],
                            [row["NPV"] for row in rows], name, color))
    fig.add_hline(y=0, line_dash="dot", line_color="#657A79")
    chart(fig, "Minimum process approach (K)", f"NPV ({currency})")
    with st.expander("Sweep results"):
        show_table(sweep)
    st.subheader("Investment uncertainty")
    st.caption("1,200 seeded draws vary the utility prices, annual operating hours and installed costs. Percentiles describe those input ranges.")
    show_table(uncertainty)
    fig = go.Figure([
        go.Box(x=values, name=name, marker_color=color, boxpoints=False, orientation="h")
        for (name, values), color in zip(samples.items(), [TEAL, NAVY])
    ])
    chart(fig, f"NPV ({currency})", "", showlegend=False)

with export_tab:
    st.subheader("Method and assumptions")
    st.markdown(
        "The model assumes steady, simultaneous operation with constant heat capacity flow rates. "
        "The shifted-temperature heat cascade gives the minimum external utility duties. A greedy "
        "allocation consumes eligible hot segments as cold demand appears, from high to low shifted temperature. "
        "It attains the utility target under ideal splitting. Area and stream-pair costs are screening "
        "estimates. Equipment count, piping, pressure drop, phase change and operability require separate evaluation."
        "\n\nThe heat pump uses a fraction of the Carnot heating COP at the specified saturation temperatures. "
        "The economic model uses constant annual operation, utility prices and maintenance. "
        "Emissions cover boiler fuel, heat pump electricity and the specified cooling factor. "
        "See the README for equations, benchmark values and scope."
    )
    stream_records = [dict(zip(FIELDS, (s.name, s.kind, s.supply, s.target, s.cp))) for s in streams]
    case_records = [{**row, "Currency": currency} for row in cases]
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for filename, records in (
            ("streams.csv", stream_records), ("heat_cascade.csv", intervals), ("exchanger_matches.csv", network["matches"]),
            ("heat_pump.csv", [hp]), ("scenario_comparison.csv", case_records), ("approach_sweep.csv", sweep),
            ("investment_uncertainty.csv", uncertainty),
        ):
            archive.writestr(filename, csv_bytes(records))
        archive.writestr("assumptions.json", json.dumps(meta, indent=2))
    st.download_button("Download study results", buffer.getvalue(), "HeatNexus_Study.zip",
                       "application/zip", type="primary")
