"""Show modeled per-cell heating and an illustrative thermal screen."""

import streamlit as st

from .pack_comparison import STRESS_R0_REDUCTION, TEMPERATURES
from .thermal import (
    DEFAULT_AMBIENT_C, DEFAULT_HEAT_CAPACITY_J_PER_K, DEFAULT_RESISTANCE_K_PER_W, FORGEZ_DOI,
    PACK_TARGET_AMBIENT_C, PACK_TARGET_C, VALIDATION_STATUS, ThermalAssumptions, compare_thermal_designs,
)


def _thermal_chart(traces, field, axis_title, title, context):
    data = [{"time_s": row["time_s"], field: row[field], "cell": row["cell_role"],
             "series": f"{row['design_id']} · {row['cell_role']}"} for row in traces]
    is_heat = field.endswith("_w")
    low, high = min(row[field] for row in data), max(row[field] for row in data)
    padding = max((high - low) * 0.08, 0.002)
    domain = [0, high + padding] if is_heat else [low - padding, high + padding]
    series = list(dict.fromkeys(row["series"] for row in data))
    spec = {
        "data": {"values": data}, "height": 190, "title": title, "description": f"{title} · {context}",
        "autosize": {"type": "fit-x", "contains": "padding"},
        "mark": {"type": "line", "strokeWidth": 2.2, "interpolate": "step-after" if is_heat else "linear"},
        "encoding": {
            "x": {"field": "time_s", "type": "quantitative", "title": "Elapsed time (s)",
                  "scale": {"domain": [0, max(row["time_s"] for row in data)], "nice": False}},
            "y": {"field": field, "type": "quantitative", "title": axis_title,
                  "scale": {"domain": domain, "zero": False, "nice": False}, "axis": {"format": ".3f"}},
            "color": {"field": "series", "type": "nominal", "legend": {"title": None, "orient": "top", "columns": 2},
                      "scale": {"domain": series, "range": ["#193a62", "#6278a4", "#007d73", "#4e9d8e"]}},
            "strokeDash": {"field": "cell", "type": "nominal", "legend": None,
                           "scale": {"domain": [traces[0]["cell_role"], "Group peers (per cell)"], "range": [[1, 0], [5, 4]]}},
            "order": {"field": "time_s", "type": "quantitative"},
            "tooltip": [{"field": "series", "type": "nominal", "title": "Cell"},
                        {"field": "time_s", "type": "quantitative", "title": "Time (s)", "format": ".2f"},
                        {"field": field, "type": "quantitative", "title": axis_title, "format": ".3f"}],
        },
    }
    st.vega_lite_chart(spec=spec, width="stretch", key=f"thermal_{field}")


def thermal_section(profile_panel):
    st.warning(f"{VALIDATION_STATUS} · {PACK_TARGET_C:g} °C at {PACK_TARGET_AMBIENT_C:g} °C ambient")
    st.caption("Assessment needs enclosure heat transfer, cell-to-cell coupling, and a representative delivery duty cycle. "
               "B2 (LFP) thermal result is unestimated.")
    fit_control, stress_control = st.columns(2)
    fit_c = fit_control.radio("Nominal electrical fit and assumed ambient", TEMPERATURES,
                              index=TEMPERATURES.index(DEFAULT_AMBIENT_C), horizontal=True,
                              format_func=lambda value: f"{value} °C", key="thermal_fit")
    stress = stress_control.toggle(f"{STRESS_R0_REDUCTION:.0%} lower R0 in one cell", value=True, key="thermal_stress")
    stress_control.caption("Synthetic mismatch in group 1" if stress else "Matched cells in every group")
    rth, cth, start = st.columns(3)
    resistance = rth.number_input("Assumed thermal resistance (K/W)", min_value=0.1, value=DEFAULT_RESISTANCE_K_PER_W,
                                  step=1.0, key="thermal_resistance")
    capacity = cth.number_input("Assumed heat capacity (J/K)", min_value=0.1, value=DEFAULT_HEAT_CAPACITY_J_PER_K,
                               step=5.0, key="thermal_capacity")
    initial_c = start.number_input("Assumed starting cell temperature (°C)", value=float(DEFAULT_AMBIENT_C),
                                   step=1.0, key="thermal_initial")
    profile_panel()

    try:
        assumptions = ThermalAssumptions(fit_c, initial_c, resistance, capacity)
        rows, traces = compare_thermal_designs(fit_c, assumptions, stress=stress)
    except (ValueError, OSError) as error:
        st.error(f"Thermal screen unavailable. {error}")
        return

    heat, temp = st.columns(2, gap="medium")
    cell_label = "Lower-R0 cell" if stress else "Cell 1"
    scenario = f"{fit_c} °C nominal, {'stress' if stress else 'matched'} cells"
    with heat:
        st.subheader("Estimated irreversible heat")
        st.caption("Per-cell dissipation from I²R0 and Vpol²/R1, including polarization in recovery.")
        st.dataframe([
            {"Design": row["design_id"], f"{cell_label} peak (W)": f"{row['peak_focal_heat_w']:.3f}",
             "Peer peak (W)": f"{row['peak_peer_heat_w']:.3f}"} for row in rows
        ], hide_index=True, width="stretch")
        _thermal_chart(traces, "irreversible_heat_w", "Electrical heat (W)", "Estimated electrical heat", scenario)
    with temp:
        st.subheader("Illustrative cell temperature")
        st.caption("One temperature node per cell with shared assumptions for B0 and A1.")
        st.dataframe([
            {"Design": row["design_id"], f"{cell_label} peak (°C)": f"{row['peak_focal_temperature_c']:.3f}",
             "Peer peak (°C)": f"{row['peak_peer_temperature_c']:.3f}"} for row in rows
        ], hide_index=True, width="stretch")
        _thermal_chart(traces, "illustrative_cell_temperature_c", "Cell temperature (°C)", "Illustrative temperature response",
                       f"{scenario}, Rth {resistance:g} K/W, Cth {capacity:g} J/K, initial {initial_c:g} °C")

    peaks = ", ".join(f"{row['design_id']} {row['peak_modeled_temperature_c']:.3f} °C" for row in rows)
    below = all(row["peak_modeled_temperature_c"] < PACK_TARGET_C for row in rows)
    outcome = f" Both stayed below {PACK_TARGET_C:g} °C in this run." if below else f" At least one reached {PACK_TARGET_C:g} °C or higher in this run."
    duration = max(row["time_s"] for row in traces)
    st.caption(f"Hottest modeled cell for the selected {duration:g} s load and inputs · {peaks}." + outcome)
    extrapolated = [f"{row['design_id']} {row['peak_current_magnitude_a']:.3f} A" for row in rows if row["current_extrapolated"]]
    if extrapolated:
        st.warning(f"Thermal input uses extrapolated cell current · {', '.join(extrapolated)} exceeded the electrical fit's "
                   f"{rows[0]['training_current_limit_a']:.3f} A training boundary.")
    else:
        st.info(f"Cell currents stayed within the electrical fit's {rows[0]['training_current_limit_a']:.3f} A training boundary.")
    st.caption(f"Lumped heat balance adapted from [Forgez et al.]({FORGEZ_DOI}). Thermal parameters are illustrative assumptions.")
