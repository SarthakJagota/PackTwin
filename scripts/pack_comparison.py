"""Round 1 design estimates and an illustrative Samsung pack load scenario."""

import argparse
import csv
from dataclasses import dataclass
from decimal import Decimal
from math import ceil, isfinite
from pathlib import Path

import numpy as np

from .extract_hppc_50soc import PROCESSED_DIR, TEMPERATURES
from .processed_outputs import staged_outputs
from .voltage_model import PARAMETERS_FILENAME, advance_rc_state, rc_step_fraction

ENERGY_TARGET_WH = 1800.0
ROUND_1 = "Round 1 submission, PotatoChips_TELIPORT_CS2_v3.pdf, p. 2"
SAMSUNG_SOURCE = (
    "Samsung SDI INR21700-50E V1.0 (2018-07-11), sections 3.1, 3.4, 3.14; "
    "https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/196/"
    "INR21700_2D00_50E-Cell-Specification_5F00_V1.0_5F00_180711.pdf"
)
LFP_SOURCE = "Keeppower IFR32700 product specifications; https://www.keeppower.com.cn/products_detail.php?id=836"
INITIAL_SOC = 0.50
STRESS_R0_REDUCTION = 0.20
LOAD_PROFILE = (("rest", 5.0, 0.0), ("discharge_20a", 20.0, 20.0),
                ("discharge_40a", 5.0, 40.0), ("recovery", 30.0, 0.0))


@dataclass(frozen=True)
class CellSpec:
    model: str
    nominal_v: float
    capacity_ah: float
    mass_g: float
    usable_dod: float
    source: str


@dataclass(frozen=True)
class PackDesign:
    series: int
    parallel: int
    cell: CellSpec


SAMSUNG_50E = CellSpec("Samsung INR21700-50E", 3.63, 4.9, 69.5, 0.90, SAMSUNG_SOURCE)
KEEPPOWER_LFP = CellSpec("Keeppower IFR32700 LFP", 3.2, 6.0, 141.0, 0.95, LFP_SOURCE)
DESIGNS = {
    "B0": PackDesign(13, 8, SAMSUNG_50E),
    "A1": PackDesign(13, 9, SAMSUNG_50E),
    "B2": PackDesign(15, 7, KEEPPOWER_LFP),
}


@dataclass(frozen=True)
class SamsungFit:
    nominal_ambient_c: int
    r0_ohm: float
    r1_ohm: float
    tau_s: float
    resting_voltage_v: float
    training_max_abs_current_a: float


@dataclass(frozen=True)
class PackSample:
    time_s: float
    phase: str
    pack_discharge_a: float
    pack_voltage_v: float
    average_soc_fraction: float
    cell_discharge_a: np.ndarray
    polarization_voltage_v: np.ndarray
    cell_r0_ohm: np.ndarray
    group_terminal_voltage_v: np.ndarray


def check_lfp_charger(charger_voltage_v=54.6):
    """Compare a charger setpoint with the specified full-charge voltage for B2."""
    if not isfinite(charger_voltage_v) or charger_voltage_v <= 0:
        raise ValueError("charger voltage must be positive and finite")
    per_cell = Decimal("3.65")
    required = DESIGNS["B2"].series * per_cell
    difference = required - Decimal(str(charger_voltage_v))
    if difference > 0:
        status = "below_full_charge_target"
    elif difference < 0:
        status = "above_full_charge_target"
    else:
        status = "at_full_charge_target"
    return {
        "full_charge_target_cell_v": float(per_cell), "full_charge_target_pack_v": float(required),
        "charger_voltage_v": charger_voltage_v, "charger_shortfall_v": float(difference),
        "charger_voltage_mismatch": difference != 0, "charger_voltage_status": status,
        "charger_target_source": LFP_SOURCE, "charger_voltage_source": "Illustrative charger setpoint",
    }


def estimate_design(design):
    """Apply the Round 1 energy and cell-only mass arithmetic to a design."""
    cell = design.cell
    count = design.series * design.parallel
    pack_v = design.series * cell.nominal_v
    pack_ah = design.parallel * cell.capacity_ah
    nominal_wh = pack_v * pack_ah
    usable_wh = nominal_wh * cell.usable_dod
    return {
        "cell_model": cell.model, "series": design.series,
        "parallel": design.parallel, "cell_count": count, "topology_source": ROUND_1,
        "nominal_cell_v": cell.nominal_v, "cell_capacity_ah": cell.capacity_ah,
        "cell_mass_g": cell.mass_g, "cell_spec_source": cell.source,
        "usable_dod_fraction": cell.usable_dod, "usable_dod_source": f"{ROUND_1}; assumption",
        "nominal_pack_v": round(pack_v, 6), "pack_capacity_ah": round(pack_ah, 6),
        "nominal_energy_wh": round(nominal_wh, 6), "estimated_usable_energy_wh": round(usable_wh, 6),
        "cell_only_mass_kg": round(count * cell.mass_g / 1000, 6),
        "usable_energy_target_wh": ENERGY_TARGET_WH, "target_source": ROUND_1,
        "usable_energy_margin_wh": round(usable_wh - ENERGY_TARGET_WH, 6),
        "energy_evidence": "Datasheet-based estimate with assumed usable DoD",
    }


def compare_designs():
    """Return sourced design estimates and the LFP voltage check as table rows."""
    charger = check_lfp_charger()
    return [
        {"design_id": design_id, **estimate_design(design), **(charger if design_id == "B2" else dict.fromkeys(charger))}
        for design_id, design in DESIGNS.items()
    ]


def load_samsung_fit(nominal_ambient_c, path=PROCESSED_DIR / PARAMETERS_FILENAME):
    """Read one exact-temperature fit and its training metadata from the fit export."""
    if nominal_ambient_c not in TEMPERATURES:
        raise ValueError(f"select a fitted nominal temperature in {TEMPERATURES}")
    with Path(path).open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        fields = ("r0_mohm", "r1_mohm", "tau_s", "training_median_resting_voltage_v", "training_max_abs_current_a")
        if set(fields).difference(reader.fieldnames or ()):
            raise ValueError("missing fit metadata. Regenerate it with python -m scripts.fit_hppc_voltage")
        rows = [row for row in reader if row["model"] == "RC" and int(row["nominal_ambient_c"]) == nominal_ambient_c]
    if len(rows) != 1:
        raise ValueError(f"expected one RC fit at {nominal_ambient_c} deg C, found {len(rows)}")
    r0, r1, tau, reference, maximum_current = (float(rows[0][field]) for field in fields)
    if not all(isfinite(value) and value > 0 for value in (r0, r1, tau, reference, maximum_current)):
        raise ValueError(f"nonpositive or non-finite fit metadata at {nominal_ambient_c} deg C")
    return SamsungFit(nominal_ambient_c, r0 / 1000, r1 / 1000, tau, reference, maximum_current)


def simulate_samsung_pack(design_id, fit, *, stress=False, step_s=0.05):
    """Return discharge-positive currents and the signed electrical polarization state."""
    design = DESIGNS[design_id]
    if design.cell != SAMSUNG_50E:
        raise ValueError("the fitted voltage model is available for Samsung designs only")
    if not isfinite(step_s) or step_s <= 0:
        raise ValueError("step_s must be positive and finite")

    shape = (design.series, design.parallel)
    resistance = np.full(shape, fit.r0_ohm)
    if stress:
        resistance[0, 0] *= 1 - STRESS_R0_REDUCTION
    resistance.setflags(write=False)
    conductance = 1 / resistance
    group_conductance = conductance.sum(axis=1)
    state = np.zeros(shape)
    soc = np.full(shape, INITIAL_SOC)
    samples = []
    phase_start = 0.0

    for phase, duration_s, pack_discharge in LOAD_PROFILE:
        steps = ceil(duration_s / step_s)
        dt = duration_s / steps
        fraction = rc_step_fraction(dt, fit.tau_s)
        final_phase = phase == LOAD_PROFILE[-1][0]
        for index in range(steps + final_phase):
            polarization = fit.r1_ohm * state
            # All branches share a voltage. Work relative to the common resting voltage.
            group_offset = ((conductance * polarization).sum(axis=1) - pack_discharge) / group_conductance
            group_voltage = fit.resting_voltage_v + group_offset
            signed_cell_current = conductance * (group_offset[:, None] - polarization)
            cell_discharge = -signed_cell_current
            if not np.allclose(cell_discharge.sum(axis=1), pack_discharge, atol=1e-10, rtol=0):
                raise RuntimeError(f"parallel group current does not balance in {design_id} at {phase}")
            samples.append(PackSample(
                phase_start + index * dt, phase, pack_discharge,
                float(group_voltage.sum()), float(soc.mean()), cell_discharge,
                polarization, resistance, group_voltage,
            ))
            if index < steps:
                state = advance_rc_state(state, signed_cell_current, fraction)
                soc += signed_cell_current * dt / (3600 * design.cell.capacity_ah)
        phase_start += duration_s
    return samples


def compare_current_sharing(design_id, nominal_ambient_c, *, step_s=0.05, include_cells=False):
    """Return aligned runs with deltas and optional cell currents and group voltages."""
    fit = load_samsung_fit(nominal_ambient_c)
    matched = simulate_samsung_pack(design_id, fit, step_s=step_s)
    stress = simulate_samsung_pack(design_id, fit, stress=True, step_s=step_s)
    limit = fit.training_max_abs_current_a
    rows = []
    for base, changed in zip(matched, stress, strict=True):
        average = float(base.cell_discharge_a.mean())
        changed_average = float(changed.cell_discharge_a.mean())
        base_peak = float(base.cell_discharge_a.max())
        changed_peak = float(changed.cell_discharge_a.max())
        base_absolute_peak = float(np.max(np.abs(base.cell_discharge_a)))
        changed_absolute_peak = float(np.max(np.abs(changed.cell_discharge_a)))
        row = {
            "design_id": design_id, "nominal_ambient_c": nominal_ambient_c,
            "time_s": round(base.time_s, 9), "phase": base.phase, "pack_discharge_a": base.pack_discharge_a,
            "matched_pack_voltage_v": base.pack_voltage_v, "stress_pack_voltage_v": changed.pack_voltage_v,
            "stress_minus_matched_pack_voltage_v": changed.pack_voltage_v - base.pack_voltage_v,
            "matched_average_cell_current_a": average, "stress_average_cell_current_a": changed_average,
            "stress_minus_matched_average_cell_current_a": changed_average - average,
            "matched_highest_cell_current_a": base_peak, "stress_highest_cell_current_a": changed_peak,
            "stress_minus_matched_highest_cell_current_a": changed_peak - base_peak,
            "stress_lower_r0_cell_current_a": float(changed.cell_discharge_a[0, 0]),
            "matched_average_soc_fraction": base.average_soc_fraction,
            "stress_average_soc_fraction": changed.average_soc_fraction,
            "max_training_current_magnitude_a": limit,
            "matched_max_cell_current_magnitude_a": base_absolute_peak,
            "stress_max_cell_current_magnitude_a": changed_absolute_peak,
            "matched_extrapolation": base_absolute_peak > limit, "stress_extrapolation": changed_absolute_peak > limit,
            "stress_max_group_balance_error_a": float(np.max(np.abs(
                changed.cell_discharge_a.sum(axis=1) - changed.pack_discharge_a))),
            "matched_evidence": "Prediction from fitted cell RC model",
            "stress_evidence": f"Synthetic: one cell in group 1 has {STRESS_R0_REDUCTION:.0%} lower R0",
        }
        if include_cells:
            row["matched_cell_discharge_a"] = base.cell_discharge_a
            row["stress_cell_discharge_a"] = changed.cell_discharge_a
            row["matched_group_terminal_voltage_v"] = base.group_terminal_voltage_v
            row["stress_group_terminal_voltage_v"] = changed.group_terminal_voltage_v
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temperature", type=int, choices=TEMPERATURES, help="run one fitted setpoint (default: both)")
    args = parser.parse_args()
    temperatures = TEMPERATURES if args.temperature is None else (args.temperature,)
    designs = compare_designs()
    traces = []
    for temperature in temperatures:
        for design_id, design in DESIGNS.items():
            if design.cell != SAMSUNG_50E:
                continue
            rows = compare_current_sharing(design_id, temperature)
            traces.extend(rows)
            average = max(row["matched_average_cell_current_a"] for row in rows)
            peak = max(row["stress_highest_cell_current_a"] for row in rows)
            matched_extra = any(row["matched_extrapolation"] for row in rows)
            stress_extra = any(row["stress_extrapolation"] for row in rows)
            print(f"{design_id} | {temperature} deg C | peak matched/average {average:.3f} A | "
                  f"peak stress cell {peak:.3f} A | extrapolation matched={matched_extra}, stress={stress_extra}")

    with staged_outputs(PROCESSED_DIR) as staging:
        for name, rows in (("pack_design_summary.csv", designs), ("pack_current_sharing.csv", traces)):
            with (staging / name).open("w", encoding="utf-8", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=tuple(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
    charger = designs[-1]
    print(f"B2 charger | {charger['full_charge_target_pack_v']:.2f} V required | "
          f"{charger['charger_voltage_v']:.2f} V illustrative | {charger['charger_shortfall_v']:.2f} V short")
    print(f"Exported {len(designs)} designs and {len(traces):,} time samples to data/processed/.")


if __name__ == "__main__":
    main()
