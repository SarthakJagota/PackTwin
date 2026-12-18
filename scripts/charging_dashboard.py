"""Display the measured cell charge evidence and the separate pack lower bound."""

import csv

import streamlit as st

from .charging import (
    CHARGE_LIMIT_URL, CHARGE_TARGET_H, DEFAULT_CHARGER_CURRENT_A, SAMSUNG_MAX_CHARGE_A, charge_lower_bound,
)
from .extract_samsung_charging import (
    CC_TARGET_A, CUTOFF_A, CV_TARGET_V, PROCESSED_DIR, SAMPLES_FILENAME, SUMMARY_FILENAME, TEMPERATURES,
)
from .pack_comparison import DESIGNS, check_lfp_charger

CHARGER_WIDGET_KEY = "charger_current_a"


def show_pack_charge_bounds(designs, charger_current):
    st.caption(f"Full-charge assumption: deliver nominal pack Ah. The {CHARGE_TARGET_H:g} h target is tested against "
               "the ideal minimum. CV tapering can increase actual time.")
    for column, (label, design) in zip(st.columns(len(designs)), designs, strict=True):
        result = charge_lower_bound(design, charger_current)
        with column:
            st.metric(f"{label} ideal minimum", f"{result['lower_bound_h']:.2f} h")
            st.markdown(f"**{result['status']}**")
            st.caption(f"{result['nominal_pack_ah']:.1f} Ah ÷ {result['effective_ceiling_a']:.2f} A · "
                       f"{result['governing_limit']} governs. Cell-side ceiling {result['cell_ceiling_a']:.2f} A.")
    st.caption(f"Cell-side ceiling uses {SAMSUNG_MAX_CHARGE_A:g} A per parallel cell from the Samsung SDI maximum "
               f"in §3.8. [Cell specification]({CHARGE_LIMIT_URL})")


def _charge_chart(data, temperature, field, label, height, reference, reference_label):
    spec = {
        "data": {"values": data}, "height": height, "title": label,
        "description": f"Measured cell {label.lower()} at nominal {temperature} °C",
        "layer": [
            {"data": {"values": [{"reference": reference}]},
             "mark": {"type": "rule", "color": "#ad580d", "strokeDash": [4, 3]},
             "encoding": {"y": {"field": "reference", "type": "quantitative", "scale": {"zero": False}},
                          "tooltip": [{"field": "reference", "type": "quantitative", "title": reference_label}]}},
            {"mark": {"type": "line", "strokeWidth": 2, "clip": True},
             "encoding": {
                 "x": {"field": "elapsed_h", "type": "quantitative", "title": "Measured elapsed time (h)",
                       "scale": {"domain": [0, max(row["elapsed_h"] for row in data)]}},
                 "y": {"field": field, "type": "quantitative", "title": label, "scale": {"zero": False}},
                 "color": {"field": "cell_id", "type": "nominal", "legend": {"title": None, "orient": "top"},
                           "scale": {"range": ["#087F77", "#356BA0", "#80528b"]}},
                 "order": {"field": "elapsed_h", "type": "quantitative"},
                 "tooltip": [{"field": "cell_id", "type": "nominal", "title": "Cell"},
                             {"field": "elapsed_h", "type": "quantitative", "title": "Hours", "format": ".3f"},
                             {"field": field, "type": "quantitative", "title": label, "format": ".3f"}],
             }},
        ],
    }
    st.vega_lite_chart(spec=spec, width="stretch", key=f"measured_charge_{field}_{temperature}")


def _show_measured_charge():
    st.subheader("Measured cell charge")
    st.caption(f"Stroebl initial check-up, step 21. Each cell followed a discharge to about 2.50 V and a 25 min rest. "
               f"Protocol: {CC_TARGET_A:.2f} A to {CV_TARGET_V:.2f} V, then taper to {CUTOFF_A:.3f} A. "
               "[Tables 1 and 6](https://doi.org/10.1038/s41597-024-03859-z)")
    temperature = st.radio("Nominal charge-test setpoint", TEMPERATURES, horizontal=True,
                           format_func=lambda value: f"{value} °C", key="charging_temperature")
    try:
        with (PROCESSED_DIR / SUMMARY_FILENAME).open(encoding="utf-8", newline="") as source:
            summaries = [row for row in csv.DictReader(source) if int(row["nominal_ambient_c"]) == temperature]
        cells = {row["cell_id"] for row in summaries if row["status"] == "complete"}
        with (PROCESSED_DIR / SAMPLES_FILENAME).open(encoding="utf-8", newline="") as source:
            data = [
                {"cell_id": row["cell_id"], "elapsed_h": float(row["elapsed_s"]) / 3600,
                 "current_a": float(row["c_cur"]), "voltage_v": float(row["c_vol"])}
                for row in csv.DictReader(source) if int(row["nominal_ambient_c"]) == temperature and row["cell_id"] in cells
            ]
    except (OSError, ValueError, KeyError) as error:
        st.warning(f"Measured charge data unavailable. Run `python -m scripts.extract_samsung_charging`. {error}")
        return
    for row in summaries:
        if row["status"] != "complete":
            st.warning(f"{row['cell_id']} · {row['status']}: {row['issue']}")
    if not data:
        st.warning("No complete measured traces are available for this setpoint.")
        return
    _charge_chart(data, temperature, "current_a", "Cell current (A)", 193, CUTOFF_A, "Protocol cutoff (A)")
    _charge_chart(data, temperature, "voltage_v", "Cell voltage (V)", 185, CV_TARGET_V, "CV target (V)")
    st.caption("Dashed lines mark the protocol cutoff and CV target. Durations and transferred charge use measured timestamps.")
    st.dataframe([
        {"Cell": row["cell_id"], "Measured (h)": f"{float(row['duration_h']):.3f}", "Charge (Ah)": f"{float(row['charge_ah']):.3f}",
         "End (V)": f"{float(row['end_voltage_v']):.4f}", "End (A)": f"{float(row['end_current_a']):.4f}"}
        for row in summaries if row["status"] == "complete"
    ], hide_index=True, width="stretch")


def charging_section():
    assessment, evidence = st.columns((1, 1.25), gap="large")
    with assessment:
        st.subheader("Pack charging assessment")
        charger = st.number_input("Illustrative charger current ceiling (A)", min_value=0.01, value=DEFAULT_CHARGER_CURRENT_A,
                                  step=1.0, format="%.2f", key=CHARGER_WIDGET_KEY)
        show_pack_charge_bounds([(key, DESIGNS[key]) for key in ("B0", "A1")], charger)
        lfp = check_lfp_charger()
        with st.container(border=True):
            st.markdown("**B2 · Full-charge setpoint**")
            st.write(f"{lfp['charger_voltage_v']:.2f} V illustrative charger vs "
                     f"{lfp['full_charge_target_pack_v']:.2f} V required. **{lfp['charger_shortfall_v']:.2f} V short.**")
            st.caption("Charge duration unestimated.")
    with evidence:
        _show_measured_charge()
