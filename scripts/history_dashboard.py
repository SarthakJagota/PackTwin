"""Streamlit controls for opening, branching, and comparing saved designs."""

import streamlit as st

from .charging import DEFAULT_CHARGER_CURRENT_A
from .charging_dashboard import CHARGER_WIDGET_KEY, show_pack_charge_bounds
from .design_history import (
    DESIGN_FIELDS, SAMSUNG_PRESETS, SCENARIO_FIELDS, Scenario, compare_parent, load_history, peak_current, save_branch,
)
from .pack_comparison import DESIGNS, TEMPERATURES


def _configuration(version):
    return f"{version.design.series}S{version.design.parallel}P"


def _input_value(field, value):
    if value is None:
        return "Not applicable"
    if field == "nominal_ambient_c":
        return f"{value} °C"
    if field == "stress":
        return "One cell at 20% lower R0" if value else "Matched cells"
    if field in ("usable_dod", "initial_soc", "r0_reduction"):
        return f"{value:.0%}"
    if field == "load_profile":
        return " · ".join(f"{current:g} A for {duration:g} s" for _, duration, current in value)
    return str(value)


def _branch_form(version):
    if version.scenario is None or version.design not in (DESIGNS["B0"], DESIGNS["A1"]):
        st.caption("New branches use the supported 13S8P and 13S9P Samsung configurations.")
        return
    with st.expander("Create a branch", expanded=version.parent_id is None):
        with st.form(f"branch-{version.id}"):
            st.caption(f"Parent: {version.name}. Saving creates a new version.")
            name = st.text_input("Branch name", key=f"branch_name_{version.id}")
            topology, ambient, mismatch = st.columns(3)
            options = tuple(SAMSUNG_PRESETS)
            parallel = topology.radio("Parallel cells", options, index=options.index(version.design.parallel),
                                      horizontal=True, format_func=lambda value: f"{value}P",
                                      key=f"branch_parallel_{version.id}")
            temperature = ambient.radio("Saved nominal setpoint", TEMPERATURES,
                                        index=TEMPERATURES.index(version.scenario.nominal_ambient_c), horizontal=True,
                                        format_func=lambda value: f"{value} °C", key=f"branch_temp_{version.id}")
            stress = mismatch.toggle("Save lower-R0 scenario", value=version.scenario.stress, key=f"branch_stress_{version.id}")
            if st.form_submit_button("Save branch", type="primary"):
                try:
                    branch = save_branch(version.id, name, parallel, temperature, stress)
                except (OSError, ValueError) as error:
                    st.error(f"Branch could not be saved. {error}")
                else:
                    st.session_state["history_open_after_save"] = branch.id
                    st.rerun()


def _show_changes(changes, fields, version):
    st.dataframe([
        {"Input": fields[field], "Parent": _input_value(field, before), "Saved version": _input_value(field, after),
         "Source or assumption": version.sources.get(field, "Samsung scenario does not apply to LFP.")}
        for field, before, after in changes
    ], hide_index=True, width="stretch")


def _show_parent_comparison(version, parent):
    comparison = compare_parent(version, parent)
    before, after = comparison["before"], comparison["after"]
    st.subheader("Compare with parent")
    st.caption(f"{parent.name} ({_configuration(parent)}) → {version.name} ({_configuration(version)})")
    energy, margin, mass = st.columns(3)
    energy.metric("Estimated usable energy", f"{after['estimated_usable_energy_wh'] / 1000:.3f} kWh",
                  f"{after['estimated_usable_energy_wh'] - before['estimated_usable_energy_wh']:+.1f} Wh vs parent")
    margin.metric("Margin to 1.8 kWh", f"{after['usable_energy_margin_wh']:+.1f} Wh",
                  f"{after['usable_energy_margin_wh'] - before['usable_energy_margin_wh']:+.1f} Wh vs parent")
    mass.metric("Cell-only mass", f"{after['cell_only_mass_kg']:.2f} kg",
                f"{after['cell_only_mass_kg'] - before['cell_only_mass_kg']:+.2f} kg vs parent", delta_color="off")

    if parent.design.cell == version.design.cell == DESIGNS["B0"].cell:
        charger = st.session_state.get(CHARGER_WIDGET_KEY, DEFAULT_CHARGER_CURRENT_A)
        with st.container(border=True):
            st.markdown("**Charging under the same charger**")
            st.caption(f"Both versions use the {charger:g} A illustrative charger ceiling set in Charging.")
            show_pack_charge_bounds([("Parent", parent.design), ("Version", version.design)], charger)

    st.markdown("**Changed design inputs**")
    if comparison["design_changes"]:
        _show_changes(comparison["design_changes"], DESIGN_FIELDS, version)
    else:
        st.caption("The saved design inputs match the parent.")
    if comparison["scenario_changes"]:
        st.markdown("**Saved scenario differences**")
        _show_changes(comparison["scenario_changes"], SCENARIO_FIELDS, version)

    if parent.scenario is not None and version.scenario is not None:
        _show_shared_current(version, parent)
    else:
        st.caption("Shared load simulation is available for Samsung-to-Samsung comparisons.")

    with st.expander("How these results were calculated"):
        st.markdown(
            f"**Estimate.** Nominal pack capacity changes from {before['pack_capacity_ah']:.1f} Ah to "
            f"{after['pack_capacity_ah']:.1f} Ah. Estimated usable energy multiplies nominal pack voltage by "
            "pack capacity and the assumed usable depth of discharge. The margin subtracts 1,800 Wh. "
            "Cell-only mass multiplies the cell count by the specified cell mass."
        )
        if parent.design.cell == version.design.cell == DESIGNS["B0"].cell:
            st.markdown("**Charging estimate.** Adding a parallel cell increases nominal pack Ah. "
                        "When the same charger governs both designs, the added Ah increases the ideal minimum time.")
        st.markdown(
            "**Simulation.** Peak current comes from the Samsung RC fit under a shared illustrative load at 50% SOC. "
            "The lower-R0 cell is a synthetic stress assumption. An extrapolation label means a cell exceeded "
            "the fit's observed current range."
        )
        st.markdown(
            "**Published measurements.** The fit uses Stroebl cell-voltage data. The held-out cell results "
            "are in Model evidence. [Stroebl dataset](https://doi.org/10.6084/m9.figshare.25975315)"
        )


def _show_shared_current(version, parent):
    st.markdown("**Peak current under shared conditions**")
    st.caption("The controls below apply to both versions during this comparison. Saved settings are kept in history.")
    ambient, mismatch = st.columns(2)
    temperature = ambient.radio("Comparison nominal setpoint", TEMPERATURES,
                                index=TEMPERATURES.index(version.scenario.nominal_ambient_c), horizontal=True,
                                format_func=lambda value: f"{value} °C", key=f"compare_temp_{version.id}")
    stress = mismatch.toggle("Use the lower-R0 cell in both simulations", value=version.scenario.stress,
                             key=f"compare_stress_{version.id}")
    scenario = Scenario(temperature, stress)
    st.caption(f"Initial SOC {scenario.initial_soc:.0%} · {_input_value('load_profile', scenario.load_profile)} · "
               f"{_input_value('stress', scenario.stress)}")
    try:
        parent_peak, parent_extrapolated = peak_current(parent, scenario)
        version_peak, version_extrapolated = peak_current(version, scenario)
    except (OSError, ValueError) as error:
        st.warning(f"Shared current simulation unavailable. {error}")
        return
    left, right = st.columns(2)
    left.metric("Parent peak cell current", f"{parent_peak:.2f} A")
    right.metric("Version peak cell current", f"{version_peak:.2f} A",
                 f"{version_peak - parent_peak:+.2f} A vs parent", delta_color="off")
    extrapolated = [label for label, flagged in (("Parent", parent_extrapolated), ("Saved version", version_extrapolated)) if flagged]
    if extrapolated:
        st.warning(f"Model extrapolation · {', '.join(extrapolated)} exceeded the observed training-current range.")
    else:
        st.info("Both simulations stay within the observed training-current range.")


def history_section():
    try:
        versions = load_history()
    except (OSError, ValueError) as error:
        st.error(f"Design history unavailable. {error}")
        return
    just_saved = st.session_state.pop("history_open_after_save", None)
    if just_saved in versions:
        st.session_state["history_version"] = just_saved
        st.success(f"Saved {versions[just_saved].name}.")
    selected = st.selectbox("Open a saved version", tuple(versions), key="history_version",
                            format_func=lambda key: f"{versions[key].name} ({_configuration(versions[key])})")
    version = versions[selected]
    st.caption(f"{_configuration(version)} · {version.design.cell.model}")
    if version.scenario is not None:
        st.caption(f"Saved scenario · {version.scenario.nominal_ambient_c} °C nominal · "
                   f"{_input_value('stress', version.scenario.stress)}")
    if version.parent_id is not None:
        _show_parent_comparison(version, versions[version.parent_id])
    _branch_form(version)
