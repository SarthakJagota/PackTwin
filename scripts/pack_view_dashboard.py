"""Current sharing controls and presentation for an individual solver frame."""

from math import fsum, isclose

import streamlit as st

from .pack_comparison import DESIGNS
from .pack_view import BASELINE_PARALLEL, GROUP_VIEW, PACK_LAYOUT, pack_figure, peak_40a_frame

FRAME_KEY = "sharing_frame_time"
PHASE_LABELS = {"rest": "Rest", "discharge_20a": "20 A discharge", "discharge_40a": "40 A discharge", "recovery": "Recovery"}


def _jump_to(time_s):
    st.session_state[FRAME_KEY] = time_s


def frame_controls(trace, case):
    st.subheader("Conceptual cell layout")
    mode, group, time, shortcut = st.columns((1.62, 0.74, 1.25, 0.87), vertical_alignment="bottom")
    view = mode.radio("3D view", (PACK_LAYOUT, GROUP_VIEW), horizontal=True, key="sharing_3d_view")
    design = DESIGNS[trace[0]["design_id"]]
    selected_group = group.selectbox("Parallel group", range(1, design.series + 1), key="sharing_group")
    peak_time = peak_40a_frame(trace, case)["time_s"]
    st.session_state.setdefault(FRAME_KEY, peak_time)
    frame_time = time.slider("Load-profile time (s)", min_value=trace[0]["time_s"], max_value=trace[-1]["time_s"],
                             step=trace[1]["time_s"] - trace[0]["time_s"], format="%.2f", key=FRAME_KEY)
    shortcut.button("Jump to 40 A peak", key="sharing_jump_peak", on_click=_jump_to, args=(peak_time,), width="stretch")
    frames = {row["time_s"]: row for row in trace}
    return view, selected_group, frames[round(frame_time, 9)]


def render_pack(frame, case, group, view, limit, peak_current):
    design_id = frame["design_id"]
    design = DESIGNS[design_id]
    added = design.series * (design.parallel - BASELINE_PARALLEL)
    if view == GROUP_VIEW:
        st.caption(f"Group {group} of {design.series} · {design.parallel} cells in parallel · {design_id} contains "
                   f"{design.series * design.parallel} cells")
    else:
        st.caption(f"{design.series * design.parallel} cells · {design.series} series groups · "
                   f"{design.parallel} cells per group · Group {group} outlined")
    figure = pack_figure(design_id, frame[f"{case}_cell_discharge_a"], group, view, stress=case == "stress",
                         training_limit=limit, peak_current=peak_current)
    st.plotly_chart(figure, width="stretch", theme=None, key="pack_current_3d",
                    config={"displaylogo": False, "scrollZoom": False})
    legend = [f"Gold indicates the {added} added A1 cells" if added else "B0 baseline"]
    if case == "stress" and (group == 1 or view == PACK_LAYOUT):
        legend.append("Magenta ring marks the synthetic lower-R0 cell")
    st.caption(" · ".join(legend) + ". Physical placement and enclosure geometry are unverified.")


def render_frame_metrics(frame, case, selected_group, limit):
    group_index = selected_group - 1
    currents = frame[f"{case}_cell_discharge_a"][group_index]
    group_total = fsum(currents)
    highest = float(max(currents)) or 0.0
    group_voltage = frame[f"{case}_group_terminal_voltage_v"][group_index]
    positions = [str(position) for position, current in enumerate(currents, start=1)
                 if isclose(current, highest, rel_tol=0, abs_tol=1e-9)]
    if len(positions) == len(currents):
        position_label = f"All {len(positions)} positions tied"
    elif len(positions) == 1:
        position_label = f"Position {positions[0]}"
    else:
        position_label = f"Positions {', '.join(positions)} tied"
    delta = None
    if case == "stress":
        matched_highest = max(frame["matched_cell_discharge_a"][group_index])
        delta = f"{highest - matched_highest:+.2f} A vs matched"

    st.caption(f"Selected frame · {frame['time_s']:.2f} s · {PHASE_LABELS[frame['phase']]} · Group {selected_group}")
    with st.container(border=True):
        st.markdown("**BMS sensor view**")
        st.caption("Simulated readings · one pack-current sensor and one voltage reading per series group · no cell-current sensors")
        pack, voltage = st.columns(2)
        pack.metric("Pack current at frame", f"{frame['pack_discharge_a']:.2f} A")
        voltage.metric("Group terminal voltage", f"{group_voltage:.4f} V")

        st.markdown("**PackTwin cell estimates**")
        avg, individual = st.columns(2)
        avg.metric("Group average cell current", f"{group_total / len(currents):.2f} A")
        individual.metric("Group highest cell current", f"{highest:.2f} A", delta=delta, delta_color="off")
        st.caption(f"Highest-current cell · {position_label} · Group current sums to {group_total:.2f} A")
        st.caption("The BMS sees total pack current and group voltage. Individual branch currents are estimated by PackTwin.")

    st.metric("Training-range boundary", f"{limit:.3f} A")
    st.caption("Electrical fit range only. BMS protection thresholds are unspecified.")
    if any(abs(value) > limit for value in currents):
        st.warning("Group extrapolation at this frame · A cell exceeds the training boundary.")
    st.caption("The vertical teal line marks this frame on both charts.")
