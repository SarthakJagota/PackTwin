"""Illustrative Samsung cell heating on the PackTwin electrical load profile."""

import argparse
import csv
from dataclasses import dataclass
from math import isfinite

import numpy as np

from .pack_comparison import PROCESSED_DIR, TEMPERATURES, load_samsung_fit, simulate_samsung_pack
from .processed_outputs import staged_outputs
from .voltage_model import rc_step_fraction

DEFAULT_AMBIENT_C = 45
DEFAULT_RESISTANCE_K_PER_W = 12.0
DEFAULT_HEAT_CAPACITY_J_PER_K = 65.0
PACK_TARGET_C = 55.0
PACK_TARGET_AMBIENT_C = 45.0
VALIDATION_STATUS = "Pack thermal target unverified"
FORGEZ_DOI = "https://doi.org/10.1016/j.jpowsour.2009.10.105"
SAMSUNG_DESIGNS = ("B0", "A1")


@dataclass(frozen=True)
class ThermalAssumptions:
    ambient_c: float = DEFAULT_AMBIENT_C
    initial_cell_c: float = DEFAULT_AMBIENT_C
    resistance_k_per_w: float = DEFAULT_RESISTANCE_K_PER_W
    heat_capacity_j_per_k: float = DEFAULT_HEAT_CAPACITY_J_PER_K

    def __post_init__(self):
        if not all(isfinite(value) for value in (self.ambient_c, self.initial_cell_c,
                                                 self.resistance_k_per_w, self.heat_capacity_j_per_k)):
            raise ValueError("Thermal inputs must be finite.")
        if self.resistance_k_per_w <= 0 or self.heat_capacity_j_per_k <= 0:
            raise ValueError("Thermal resistance and heat capacity must be positive.")


def electrical_heat_components_w(current_a, r0_ohm, polarization_v, r1_ohm):
    """Return modeled irreversible dissipation in R0 and R1, each in watts."""
    return np.square(current_a) * r0_ohm, np.square(polarization_v) / r1_ohm


def advance_temperature_c(initial_c, heat_w, duration_s, assumptions):
    """Advance one lumped node under constant heat and ambient on the interval."""
    resistance = assumptions.resistance_k_per_w
    steady_c = assumptions.ambient_c + resistance * heat_w
    fraction = rc_step_fraction(duration_s, resistance * assumptions.heat_capacity_j_per_k)
    return initial_c + (steady_c - initial_c) * fraction


def simulate_thermal_design(design_id, fit, assumptions, *, stress=False):
    """Solve every cell, returning the first group's focal and peer traces plus pack-wide extrema."""
    electrical = simulate_samsung_pack(design_id, fit, stress=stress)
    currents = np.stack([row.cell_discharge_a for row in electrical])
    polarization = np.stack([row.polarization_voltage_v for row in electrical])
    times = np.array([row.time_s for row in electrical])
    ohmic, rc_heat = electrical_heat_components_w(currents, electrical[0].cell_r0_ohm, polarization, fit.r1_ohm)
    heat = ohmic + rc_heat

    temperatures = np.empty_like(heat)
    temperatures[0] = assumptions.initial_cell_c
    for index, duration_s in enumerate(np.diff(times), start=1):
        temperatures[index] = advance_temperature_c(temperatures[index - 1], heat[index - 1], duration_s, assumptions)

    scenario = "stress" if stress else "matched"
    focal_label = "Lower-R0 cell" if stress else "Cell 1"
    metadata = {"design_id": design_id, "nominal_fit_c": fit.nominal_ambient_c, "scenario": scenario}
    limit = fit.training_max_abs_current_a
    abs_current = np.abs(currents)
    # Other cells in group 1 share identical parameters and initial conditions.
    first_group = {
        focal_label: (currents[:, 0, 0], polarization[:, 0, 0], ohmic[:, 0, 0], rc_heat[:, 0, 0], temperatures[:, 0, 0]),
        "Group peers (per cell)": (currents[:, 0, 1], polarization[:, 0, 1], ohmic[:, 0, 1], rc_heat[:, 0, 1], temperatures[:, 0, 1]),
    }
    traces = []
    for role, (current, vpol, q0, q1, temp) in first_group.items():
        for index, entry in enumerate(electrical):
            traces.append({
                **metadata, "cell_role": role, "time_s": round(entry.time_s, 9), "phase": entry.phase,
                "pack_discharge_a": entry.pack_discharge_a, "cell_discharge_a": float(current[index]),
                "polarization_voltage_v": float(vpol[index]),
                "ohmic_heat_w": float(q0[index]), "polarization_heat_w": float(q1[index]),
                "irreversible_heat_w": float(q0[index] + q1[index]), "illustrative_cell_temperature_c": float(temp[index]),
                "current_extrapolated": bool(abs(current[index]) > limit),
            })

    summary = {
        **metadata, "ambient_c": assumptions.ambient_c, "initial_cell_c": assumptions.initial_cell_c,
        "thermal_resistance_k_per_w": assumptions.resistance_k_per_w, "heat_capacity_j_per_k": assumptions.heat_capacity_j_per_k,
        "peak_focal_heat_w": float(heat[:, 0, 0].max()), "peak_peer_heat_w": float(heat[:, 0, 1].max()),
        "peak_focal_temperature_c": float(temperatures[:, 0, 0].max()), "peak_peer_temperature_c": float(temperatures[:, 0, 1].max()),
        "peak_modeled_heat_w": float(heat.max()), "peak_modeled_temperature_c": float(temperatures.max()),
        "peak_current_magnitude_a": float(abs_current.max()), "training_current_limit_a": limit,
        "current_extrapolated": bool(np.any(abs_current > limit)), "target_temperature_c": PACK_TARGET_C,
        "target_ambient_c": PACK_TARGET_AMBIENT_C, "validation_status": VALIDATION_STATUS,
    }
    return summary, traces


def compare_thermal_designs(nominal_fit_c, assumptions, *, stress=False):
    """Apply the same fitted setpoint, load, and thermal assumptions to B0 and A1."""
    fit = load_samsung_fit(nominal_fit_c)
    summaries, traces = [], []
    for design_id in SAMSUNG_DESIGNS:
        summary, samples = simulate_thermal_design(design_id, fit, assumptions, stress=stress)
        summaries.append(summary)
        traces.extend(samples)
    return summaries, traces


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--temperature", type=int, choices=TEMPERATURES, default=DEFAULT_AMBIENT_C,
                        help="nominal electrical fit and assumed ambient temperature in deg C")
    parser.add_argument("--initial-cell-c", type=float, help="initial temperature in deg C (default: ambient)")
    parser.add_argument("--resistance-k-per-w", type=float, default=DEFAULT_RESISTANCE_K_PER_W)
    parser.add_argument("--heat-capacity-j-per-k", type=float, default=DEFAULT_HEAT_CAPACITY_J_PER_K)
    parser.add_argument("--stress", action="store_true", help="lower R0 of cell 1 in group 1 by 20 percent")
    args = parser.parse_args()
    try:
        assumptions = ThermalAssumptions(
            args.temperature, args.temperature if args.initial_cell_c is None else args.initial_cell_c,
            args.resistance_k_per_w, args.heat_capacity_j_per_k,
        )
        summaries, traces = compare_thermal_designs(args.temperature, assumptions, stress=args.stress)
    except (OSError, ValueError) as error:
        parser.error(str(error))

    with staged_outputs(PROCESSED_DIR) as staging:
        for name, rows in (("thermal_summary.csv", summaries), ("thermal_cell_traces.csv", traces)):
            with (staging / name).open("w", encoding="utf-8", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=tuple(rows[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)

    print(f"Illustrative assumptions: ambient {assumptions.ambient_c:g} deg C, initial {assumptions.initial_cell_c:g} deg C, "
          f"Rth {assumptions.resistance_k_per_w:g} K/W, Cth {assumptions.heat_capacity_j_per_k:g} J/K.")
    for row in summaries:
        print(f"{row['design_id']} | {row['scenario']} | focal / peer peak heat "
              f"{row['peak_focal_heat_w']:.3f} / {row['peak_peer_heat_w']:.3f} W | focal / peer peak temperature "
              f"{row['peak_focal_temperature_c']:.3f} / {row['peak_peer_temperature_c']:.3f} deg C | "
              f"peak modeled {row['peak_modeled_temperature_c']:.3f} deg C | maximum cell current "
              f"{row['peak_current_magnitude_a']:.3f} A | extrapolated={row['current_extrapolated']}")
    print(f"{PACK_TARGET_C:g} deg C at {PACK_TARGET_AMBIENT_C:g} deg C ambient | {VALIDATION_STATUS}. B2 thermal result unestimated.")


if __name__ == "__main__":
    main()
