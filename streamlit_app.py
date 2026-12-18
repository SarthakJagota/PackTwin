"""Local PackTwin dashboard backed by the command-line comparison engine."""

import csv
from html import escape

import streamlit as st

from scripts.charging_dashboard import charging_section
from scripts.history_dashboard import history_section
from scripts.pack_view_dashboard import frame_controls, render_frame_metrics, render_pack
from scripts.thermal_dashboard import thermal_section
from scripts.pack_comparison import (
    INITIAL_SOC, LOAD_PROFILE, PROCESSED_DIR, STRESS_R0_REDUCTION, TEMPERATURES,
    compare_current_sharing, compare_designs,
)

DATASET_URL = "https://doi.org/10.6084/m9.figshare.25975315"
DESIGN_NAMES = {"B0": "Baseline", "A1": "Extra parallel cell", "B2": "LFP alternative"}
STYLES = """
<style>
.stMainBlockContainer { max-width: 81rem; padding-top: 2.8rem; padding-bottom: 2.5rem; }
.packtwin-header {
    border-radius: 16px; padding: 1.15rem 1.6rem; color: white;
    background: linear-gradient(110deg, #102740, #153752 70%, #125550);
}
.packtwin-header h1 { font-size: 2.45rem; letter-spacing: -.045em; line-height: 1.15; margin: 0; padding: 0; color: white; }
.packtwin-header p { margin: .2rem 0 0; color: #d5e5ef; font-size: 1rem; }
.packtwin-card {
    min-height: 12.3rem; box-sizing: border-box; padding: .95rem 1.1rem;
    background: #fff; border: 1px solid #d7e1e9; border-radius: 12px;
}
.packtwin-card.selected { border-color: #087f77; box-shadow: inset 0 3px 0 #087f77; }
.packtwin-card h3 { font-size: 1.13rem; margin: 0; padding: 0; }
.packtwin-card .cell { color: #4b6276; margin: .15rem 0 .65rem; }
.packtwin-card .energy { font-size: 1.85rem; font-weight: 720; line-height: 1.12; }
.packtwin-card dl { display: grid; grid-template-columns: 1fr auto; gap: .3rem .75rem; margin: .65rem 0 0; }
.packtwin-card dt, .packtwin-card dd { margin: 0; font-size: .92rem; }
.packtwin-card dd { font-weight: 650; font-variant-numeric: tabular-nums; }
.packtwin-card .above { color: #05665e; }
.packtwin-card .below { color: #9b410b; }
.packtwin-note { color: #435c71; font-size: .88rem; }
.packtwin-profile { display: flex; flex-wrap: wrap; gap: .45rem; margin: -.14rem 0 .15rem; }
.packtwin-profile span {
    border: 1px solid #d9e4eb; border-radius: 6px; background: white;
    padding: .24rem .58rem; font-size: .88rem; color: #3b566b;
}
.packtwin-profile strong { color: #122d44; }
[data-testid="stTabs"] button[role="tab"] { padding-inline: 1rem; }
[data-testid="stTabs"] button[role="tab"] p { font-size: 1.03rem; font-weight: 630; }
[data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; }
@media (max-width: 680px) {
    .packtwin-header h1 { font-size: 2.05rem; }
    .packtwin-card { min-height: auto; }
}
</style>
"""


def compare_section():
    rows = {row["design_id"]: row for row in compare_designs()}
    baseline = rows["B0"]
    target = baseline["usable_energy_target_wh"] / 1000
    st.caption(f"Round 1 estimates · {target:.1f} kWh usable energy target · Mass covers cells only")
    selected_id = st.radio("Inspect design", tuple(rows), horizontal=True, key="inspect_design")
    for column, (design_id, row) in zip(st.columns(3), rows.items(), strict=True):
        margin = row["usable_energy_margin_wh"]
        margin_status = "below" if margin < 0 else "above"
        active = " selected" if design_id == selected_id else ""
        with column:
            st.html(f"""
                <article class="packtwin-card{active}">
                    <h3>{design_id} · {row['series']}S{row['parallel']}P</h3>
                    <p class="cell">{escape(row['cell_model'])}</p>
                    <div class="energy">{row['estimated_usable_energy_wh'] / 1000:.3f} kWh</div>
                    <div class="packtwin-note">Estimated usable energy</div>
                    <dl>
                        <dt>Target margin</dt><dd class="{margin_status}">{margin:+.1f} Wh</dd>
                        <dt>Cell-only mass</dt><dd>{row['cell_only_mass_kg']:.2f} kg</dd>
                    </dl>
                </article>
                """)

    row = rows[selected_id]
    st.subheader(f"{selected_id} · {DESIGN_NAMES[selected_id]}")
    inputs, change = st.columns((1.45, 1), gap="medium")
    with inputs:
        with st.container(border=True):
            st.markdown("**Design inputs**")
            st.markdown(
                f"Nominal cell **{row['nominal_cell_v']:.2f} V** · **{row['cell_capacity_ah']:.1f} Ah** · "
                f"**{row['cell_mass_g']:g} g**  \n"
                f"Usable depth of discharge **{row['usable_dod_fraction']:.0%}** · Round 1 assumption  \n"
                f"Nominal pack **{row['nominal_pack_v']:.2f} V** · **{row['pack_capacity_ah']:.1f} Ah** · "
                f"**{row['nominal_energy_wh'] / 1000:.3f} kWh**"
            )
            spec_url = row["cell_spec_source"].rsplit("; ", 1)[-1]
            mass_basis = "Maximum cell mass" if selected_id in ("B0", "A1") else "Approximate cell mass"
            st.caption(f"{mass_basis} from the [cell specification]({spec_url}). Topology and usable DoD from the Round 1 submission, p. 2.")
    with change:
        with st.container(border=True):
            st.markdown("**Change from B0**")
            if selected_id == "B0":
                st.caption("B0 is the reference design. Select A1 or B2 to see the changes.")
            else:
                energy = row["estimated_usable_energy_wh"] - baseline["estimated_usable_energy_wh"]
                mass = row["cell_only_mass_kg"] - baseline["cell_only_mass_kg"]
                st.markdown(
                    f"**{energy:+.1f} Wh** estimated usable energy and target margin  \n"
                    f"**{mass:+.2f} kg** cell-only mass  \n"
                    f"**{baseline['series']}S{baseline['parallel']}P → {row['series']}S{row['parallel']}P** topology"
                )

    if selected_id == "B2":
        with st.container(border=True):
            st.markdown("**B2 charger voltage check**")
            charger, full, gap = st.columns(3)
            charger.metric("Illustrative charger", f"{row['charger_voltage_v']:.2f} V")
            full.metric("Full-charge setpoint", f"{row['full_charge_target_pack_v']:.2f} V")
            gap.metric("Charger shortfall", f"{row['charger_shortfall_v']:.2f} V")
            st.warning(f"Below the specified full-charge setpoint. The {row['series']} series cells require "
                       f"{row['full_charge_target_cell_v']:.2f} V per cell. This check compares voltage setpoints.")


def profile_panel():
    phases = [f"<span>Initial SOC <strong>{INITIAL_SOC:.0%}</strong></span>"]
    for phase, duration, current in LOAD_PROFILE:
        name = f"{current:g} A discharge" if current else phase.capitalize()
        phases.append(f"<span><strong>{name}</strong> · {duration:g} s</span>")
    st.html(f'<div class="packtwin-profile" aria-label="Simulated load profile">{"".join(phases)}</div>')


def sharing_charts(trace, case, limit, frame_time):
    """Build two aligned display charts from the engine's time-series rows."""
    context = (f"{trace[0]['design_id']} at nominal {trace[0]['nominal_ambient_c']} °C, {case} scenario, "
               f"selected frame {frame_time:.2f} s")
    data = [{
        "time_s": row["time_s"], "Average cell": row[f"{case}_average_cell_current_a"],
        "Highest cell": row[f"{case}_highest_cell_current_a"],
        "pack_voltage_v": row[f"{case}_pack_voltage_v"], "pack_discharge_a": row["pack_discharge_a"],
    } for row in trace]
    axis = {"grid": False, "labelColor": "#435c71", "titleColor": "#435c71", "labelFontSize": 12,
            "titleFontSize": 12, "domainColor": "#9eafbc", "tickColor": "#9eafbc"}
    x = {"field": "time_s", "type": "quantitative", "title": "Elapsed time (s)",
         "scale": {"domain": [trace[0]["time_s"], trace[-1]["time_s"]], "nice": False},
         "axis": {**axis, "tickCount": 7}}
    config = {"background": "#fff", "view": {"stroke": None}, "title": {"anchor": "start", "color": "#152e45",
               "fontSize": 16, "offset": 8}, "legend": {"labelFontSize": 12, "labelColor": "#314e64"}}
    y_axis = {**axis, "grid": True, "gridColor": "#e5edf3", "minExtent": 48, "tickCount": 5}
    compact_x = {**x, "title": None, "axis": {**x["axis"], "labels": False, "ticks": False}}
    frame_rule = {
        "data": {"values": [{"time_s": frame_time}]},
        "mark": {"type": "rule", "color": "#087f77", "strokeWidth": 2.0},
        "encoding": {"x": x, "tooltip": [
            {"field": "time_s", "type": "quantitative", "title": "Selected frame (s)", "format": ".2f"},
        ]},
    }
    current_spec = {
        "data": {"values": data}, "height": 125, "config": config, "title": "Cell current",
        "autosize": {"type": "fit-x", "contains": "padding"},
        "description": f"Average and highest cell current for {context}",
        "layer": [
            {
                "data": {"values": [{"limit": limit}]},
                "mark": {"type": "rule", "color": "#ad580d", "strokeWidth": 1.7, "strokeDash": [5, 4]},
                "encoding": {"y": {"field": "limit", "type": "quantitative"}, "tooltip": [
                    {"field": "limit", "type": "quantitative", "title": "Training boundary (A)", "format": ".3f"},
                ]},
            },
            {
                "transform": [{"fold": ["Highest cell", "Average cell"], "as": ["series", "current_a"]}],
                "mark": {"type": "line", "interpolate": "step-after"},
                "encoding": {
                    "x": compact_x,
                    "y": {"field": "current_a", "type": "quantitative", "title": "Current (A)", "axis": y_axis},
                    "color": {"field": "series", "type": "nominal", "legend": {"title": None, "orient": "top"},
                              "scale": {"domain": ["Average cell", "Highest cell"], "range": ["#007d73", "#193a62"]}},
                    "strokeDash": {"field": "series", "type": "nominal", "legend": None,
                                   "scale": {"domain": ["Average cell", "Highest cell"], "range": [[5, 3], [1, 0]]}},
                    "strokeWidth": {"field": "series", "type": "nominal", "legend": None,
                                    "scale": {"domain": ["Average cell", "Highest cell"], "range": [1.9, 3.3]}},
                    "order": {"field": "time_s", "type": "quantitative"},
                    "tooltip": [{"field": "time_s", "type": "quantitative", "title": "Time (s)", "format": ".2f"},
                                {"field": "series", "type": "nominal", "title": "Trace"},
                                {"field": "current_a", "type": "quantitative", "title": "Cell current (A)", "format": ".3f"}],
                },
            },
            {**frame_rule, "encoding": {**frame_rule["encoding"], "x": compact_x}},
        ],
    }
    voltage_spec = {
        "data": {"values": data}, "height": 90, "config": config, "title": "Pack voltage",
        "autosize": {"type": "fit-x", "contains": "padding"},
        "description": f"Pack terminal voltage for {context}",
        "encoding": {"x": x},
        "layer": [
            {
                "mark": {"type": "line", "color": "#356ba0", "strokeWidth": 2.6, "interpolate": "step-after"},
                "encoding": {
                    "y": {"field": "pack_voltage_v", "type": "quantitative", "title": "Voltage (V)",
                          "axis": {**y_axis, "format": ".1f"}, "scale": {"zero": False}},
                    "tooltip": [{"field": "time_s", "type": "quantitative", "title": "Time (s)", "format": ".2f"},
                                {"field": "pack_voltage_v", "type": "quantitative", "title": "Pack voltage (V)", "format": ".3f"},
                                {"field": "pack_discharge_a", "type": "quantitative", "title": "Pack discharge (A)", "format": ".0f"}],
                },
            },
            frame_rule,
        ],
    }
    with st.container(border=True):
        st.vega_lite_chart(spec=current_spec, width="stretch", theme=None, key="cell_current_chart")
        st.vega_lite_chart(spec=voltage_spec, width="stretch", theme=None, key="pack_voltage_chart")


def sharing_section():
    design, temperature, mismatch = st.columns((1, 1, 1.3))
    design_id = design.radio("Samsung design", ("B0", "A1"), horizontal=True, key="sharing_design")
    temp = temperature.radio("Nominal chamber setpoint", TEMPERATURES, format_func=lambda value: f"{value} °C",
                             horizontal=True, key="sharing_temperature")
    stress = mismatch.toggle("20% lower R0 in one cell", key="sharing_stress")
    mismatch.caption("Synthetic current-sharing assumption" if stress else "Matched cells in every group")
    profile_panel()

    try:
        trace = compare_current_sharing(design_id, temp, include_cells=True)
    except (OSError, ValueError) as error:
        st.error(f"Pack simulation unavailable. Run `python -m scripts.fit_hppc_voltage` to refresh the fitted data. {error}")
        return

    case = "stress" if stress else "matched"
    average = max(row[f"{case}_average_cell_current_a"] for row in trace)
    peak = max(row[f"{case}_highest_cell_current_a"] for row in trace)
    matched_peak = max(row["matched_highest_cell_current_a"] for row in trace)
    limit = trace[0]["max_training_current_magnitude_a"]
    view, group, frame = frame_controls(trace, case)
    pack, evidence = st.columns((1.1, 1), gap="medium")
    with pack:
        with st.container(border=True):
            render_pack(frame, case, group, view, limit, max(row[f"{case}_max_cell_current_magnitude_a"] for row in trace))
    with evidence:
        render_frame_metrics(frame, case, group, limit)
        sharing_charts(trace, case, limit, frame["time_s"])

    peak_load_start = max(trace, key=lambda row: row["pack_discharge_a"])
    avg, individual, voltage = st.columns(3)
    avg.metric("Peak average cell current", f"{average:.2f} A")
    individual.metric("Peak individual cell current", f"{peak:.2f} A",
                      delta=f"{peak - matched_peak:+.2f} A vs matched", delta_color="off")
    voltage.metric("Pack voltage at 40 A onset", f"{peak_load_start[f'{case}_pack_voltage_v']:.3f} V")
    if any(row[f"{case}_extrapolation"] for row in trace):
        st.warning("Model extrapolation · An individual cell exceeds the observed training-current range.")
    else:
        st.info("Within the training-current range for this scenario.")
    st.caption("Simulated Samsung pack from the 50% SOC cell model. The dashed amber line marks the highest "
               "current magnitude in the fit data. Positive current denotes discharge."
               + ("" if stress else " Matched cells share equally, so the current traces overlap."))


def evidence_section():
    st.subheader("Held-out Samsung 50E cell voltage")
    st.caption("Measured cell voltage and model predictions for TP_k01_03 at 50% SOC. "
               "The fit used two other cells. Setpoints are nominal chamber temperatures.")
    metrics_path = PROCESSED_DIR / "hppc_voltage_held_out_metrics.csv"
    figure_path = PROCESSED_DIR / "hppc_voltage_held_out.png"
    try:
        st.image(figure_path.read_bytes(), width="stretch")
    except FileNotFoundError:
        st.warning("Held-out figure unavailable. Run `python -m scripts.fit_hppc_voltage` to regenerate it.")
    except OSError:
        st.warning("The held-out figure could not be read. The rest of the dashboard is still available.")

    try:
        with metrics_path.open(encoding="utf-8", newline="") as source:
            results = {(row["nominal_ambient_c"], row["phase"], row["model"]): row for row in csv.DictReader(source)}
    except FileNotFoundError:
        st.warning("Held-out RMSE unavailable. Run `python -m scripts.fit_hppc_voltage` to regenerate it.")
    except OSError:
        st.warning("The held-out RMSE file could not be read.")
    else:
        st.markdown("**Held-out voltage RMSE**")
        table = []
        onset_errors = []
        for temp in TEMPERATURES:
            for phase in ("discharge", "recovery"):
                rc = results[str(temp), phase, "RC"]
                simple = results[str(temp), phase, "R0-only"]
                table.append({"Nominal setpoint": f"{temp} °C", "Phase": phase.capitalize(),
                              "First-order RC (mV)": f"{float(rc['rmse_mv']):.2f}",
                              "R0 only (mV)": f"{float(simple['rmse_mv']):.2f}"})
                if phase == "discharge":
                    onset_errors.append(f"{float(rc['worst_abs_error_mv']):.2f} mV at {temp} °C")
        st.dataframe(table, hide_index=True, width="stretch")
        st.caption(f"The largest RC discharge errors occurred near current onset ({' and '.join(onset_errors)}). "
                   "The pack traces are simulations based on the cell fit. Pack-level measurements are pending.")

    pending_temp, pending_charge = st.columns(2)
    pending_temp.metric("Pack temperature", "Pending", help="See Thermal for the illustrative cell response and pack validation status.")
    pending_charge.metric("Charging time", "Pending", help="See Charging for the ideal lower bound. Actual pack charging time is unmeasured.")
    st.markdown(f"[Stroebl et al. · Multi-Stage Lithium Ion Battery Aging Study]({DATASET_URL})")


def main():
    st.set_page_config(page_title="PackTwin · Pack comparison", layout="wide")
    st.html(STYLES)
    st.html("""
        <header class="packtwin-header">
            <h1>PackTwin</h1>
            <p>Battery pack comparison for a 48 V delivery scooter</p>
        </header>
        """)
    designs, sharing, charging, thermal, evidence, history = st.tabs(
        ("Compare designs", "Current sharing", "Charging", "Thermal", "Model evidence", "Design history")
    )
    with designs:
        compare_section()
    with sharing:
        sharing_section()
    with charging:
        charging_section()
    with thermal:
        thermal_section(profile_panel)
    with evidence:
        evidence_section()
    with history:
        history_section()


if __name__ == "__main__":
    main()
