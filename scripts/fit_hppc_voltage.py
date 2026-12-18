"""Fit and evaluate cell-voltage models on the Samsung 50% SOC HPPC pulses."""

import csv
from dataclasses import dataclass
from itertools import chain, groupby

import matplotlib
import numpy as np
from scipy.optimize import least_squares

from .extract_hppc_50soc import (
    DISCHARGE_STEPS, METADATA, PROCESSED_DIR, SAMPLES_FILENAME, SPLITS,
    SUMMARY_FILENAME, TEMPERATURES, elapsed_ms,
)
from .processed_outputs import staged_outputs
from .voltage_model import PARAMETERS_FILENAME, VoltageModel

matplotlib.use("Agg")
from matplotlib import pyplot as plt

PHASES = ("discharge", "recovery")
MIN_RESISTANCE_OHM = 1e-6
MIN_TAU_S = 0.001


@dataclass(frozen=True)
class Pulse:
    cell_id: str
    temperature: int
    split: str
    pulse_id: str
    step_code: str
    run_time: tuple[str, ...]
    time: np.ndarray
    current: np.ndarray
    voltage: np.ndarray
    discharge_samples: int
    reference: float


def load_pulses(split):
    with (PROCESSED_DIR / SUMMARY_FILENAME).open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if "baseline_status" not in (reader.fieldnames or []):
            raise ValueError("missing baseline columns. Rerun scripts.extract_hppc_50soc")
        references = {}
        for row in reader:
            if SPLITS[row["cell_id"]] != row["split"]:
                raise ValueError(f"split mismatch for {row['pulse_id']}")
            if row["split"] != split:
                continue
            if row["status"] != "complete" or row["baseline_status"] != "valid":
                print(f"Excluded {row['pulse_id']}: {row['issue'] or row['baseline_issue']}")
                continue
            if row["pulse_id"] in references:
                raise ValueError(f"duplicate pulse summary: {row['pulse_id']}")
            references[row["pulse_id"]] = row

    pulses = []
    with (PROCESSED_DIR / SAMPLES_FILENAME).open(encoding="utf-8", newline="") as source:
        groups = groupby(csv.DictReader(source), key=lambda row: row["pulse_id"])
        for pulse_id, group in groups:
            first = next(group)
            if first["split"] != split or pulse_id not in references:
                continue
            row = references.pop(pulse_id)
            samples = list(chain((first,), group))
            if any(any(sample[key] != row[key] for key in METADATA) for sample in samples):
                raise ValueError(f"sample metadata disagrees with summary for {pulse_id}")
            discharge = int(row["pulse_samples"])
            recovery = int(row["recovery_samples"])
            if [sample["phase"] for sample in samples] != ["discharge"] * discharge + ["recovery"] * recovery:
                raise ValueError(f"unexpected phase order or sample count for {pulse_id}")

            run_time = tuple(sample["run_time"] for sample in samples)
            start = elapsed_ms(run_time[0])
            time = np.array([elapsed_ms(value) - start for value in run_time]) / 1000
            current = np.array([float(sample["c_cur"]) for sample in samples])
            voltage = np.array([float(sample["c_vol"]) for sample in samples])
            reference = float(row["baseline_voltage_v"])
            if not np.all(np.diff(time) > 0) or not np.isfinite(reference):
                raise ValueError(f"invalid sample times or voltage reference for {pulse_id}")
            if not np.isfinite(current).all() or not np.isfinite(voltage).all():
                raise ValueError(f"non-finite voltage or current in {pulse_id}")
            pulses.append(Pulse(
                row["cell_id"], int(row["nominal_ambient_c"]), split, pulse_id,
                row["pulse_step_type"], run_time, time, current, voltage, discharge, reference,
            ))
    if references:
        raise ValueError(f"missing extracted samples for {', '.join(references)}")
    return pulses


def fit_models(training):
    if any(pulse.split != "train" for pulse in training):
        raise ValueError("model fitting requires training pulses only")
    train_cells = {cell for cell, split in SPLITS.items() if split == "train"}
    if {p.cell_id for p in training} != train_cells or {p.step_code for p in training} != DISCHARGE_STEPS:
        raise ValueError("each training temperature requires both training cells and all three pulse levels")

    current = np.concatenate([pulse.current for pulse in training])
    voltage_drop = np.concatenate([pulse.voltage - pulse.reference for pulse in training])
    r0_only = max(MIN_RESISTANCE_OHM, float((current @ voltage_drop) / (current @ current)))

    def residual(parameters):
        model = VoltageModel(*parameters)
        return np.concatenate([
            model.predict(pulse.time, pulse.current, pulse.reference) - pulse.voltage
            for pulse in training
        ])

    fit = least_squares(
        residual, x0=(r0_only, 0.010, 5.0),
        bounds=((MIN_RESISTANCE_OHM, MIN_RESISTANCE_OHM, MIN_TAU_S), np.inf),
        x_scale=(0.020, 0.010, 5.0),
    )
    if not fit.success:
        raise RuntimeError(f"RC least squares did not converge: {fit.message}")
    if any(fit.active_mask):
        print(f"{training[0].temperature} deg C: an RC parameter reached its lower bound")
    return {"RC": VoltageModel(*map(float, fit.x)), "R0-only": VoltageModel(r0_only)}


def phase_metrics(traces, phase):
    sample_count = sum_squared_mv = 0
    worst_abs_mv = -1.0
    for pulse, predicted in traces:
        start, stop = (0, pulse.discharge_samples) if phase == "discharge" else (
            pulse.discharge_samples, len(pulse.time),
        )
        error_mv = (predicted[start:stop] - pulse.voltage[start:stop]) * 1000
        sample_count += error_mv.size
        sum_squared_mv += error_mv @ error_mv
        offset = int(np.argmax(np.abs(error_mv)))
        if abs(error_mv[offset]) > worst_abs_mv:
            worst_abs_mv = abs(error_mv[offset])
            index = start + offset
            worst = {
                "worst_abs_error_mv": worst_abs_mv,
                "worst_signed_error_mv": error_mv[offset],
                "worst_pulse_id": pulse.pulse_id,
                "worst_run_time": pulse.run_time[index],
                "worst_elapsed_s": pulse.time[index],
                "worst_current_a": pulse.current[index],
                "worst_measured_v": pulse.voltage[index],
                "worst_predicted_v": predicted[index],
            }
    return {"samples": sample_count, "rmse_mv": np.sqrt(sum_squared_mv / sample_count), **worst}


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=tuple(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def plot_held_out(path, traces):
    fig, axes = plt.subplots(len(TEMPERATURES), 2, figsize=(11, 6.5), width_ratios=(2.0, 1),
                            layout="constrained", squeeze=False)
    fig.suptitle("50% SOC cell-voltage check | three Samsung INR21700-50E cells\n"
                 "TP_k01_03 held out · nominal chamber setpoints", fontsize=15)
    for temperature, (full, onset) in zip(TEMPERATURES, axes):
        pulse, predictions = traces[temperature]
        series = (
            (pulse.voltage, "Measured", "#1e293b", "-"),
            (predictions["RC"], "First-order RC", "#007a76", "--"),
            (predictions["R0-only"], "R0 only", "#b45309", ":"),
        )
        recovery = pulse.time[pulse.discharge_samples]
        full.axvspan(recovery, pulse.time[-1], color="#eef4f7", zorder=0)
        full.axvline(recovery, color="#748290", linewidth=0.8, linestyle="--")
        for axis in (full, onset):
            for voltage, label, color, style in series:
                axis.plot(pulse.time, voltage, label=label, color=color, linestyle=style, linewidth=1.5)
            axis.grid(axis="y", alpha=0.25)
            axis.set_ylabel("Cell voltage (V)")
        full.set_xlim(0, pulse.time[-1])
        full.set_title(f"{temperature} °C | step {pulse.step_code}, discharge and recovery", loc="left")
        onset.set_title("Pulse onset", loc="left")
        onset.set_xlim(0, 0.8)
        early = np.concatenate([voltage[pulse.time <= 0.8] for voltage, *_ in series])
        onset.set_ylim(early.min() - 0.005, early.max() + 0.005)
    axes[0, 0].legend(loc="best", frameon=False)
    fig.supxlabel("Elapsed time from first discharge-coded sample (s)")
    fig.savefig(path, dpi=180)
    plt.close(fig)


def main():
    training = load_pulses("train")
    models = {
        temperature: fit_models([pulse for pulse in training if pulse.temperature == temperature])
        for temperature in TEMPERATURES
    }
    held_out = load_pulses("held_out")
    if {pulse.temperature for pulse in held_out} != set(TEMPERATURES):
        raise ValueError("held-out evaluation requires a valid pulse at each nominal temperature")

    parameters = []
    per_pulse = []
    held_out_metrics = []
    figure_traces = {}
    for temperature, temperature_models in models.items():
        train = [pulse for pulse in training if pulse.temperature == temperature]
        test = [pulse for pulse in held_out if pulse.temperature == temperature]
        resting_voltage = float(np.median([pulse.reference for pulse in train]))
        training_max_current = max(float(np.max(np.abs(pulse.current))) for pulse in train)
        figure_predictions = {}
        for name, model in temperature_models.items():
            parameters.append({
                "nominal_ambient_c": temperature, "model": name, "r0_mohm": 1000 * model.r0,
                "r1_mohm": None if model.r1 is None else 1000 * model.r1, "tau_s": model.tau,
                "training_cells": ",".join(sorted({pulse.cell_id for pulse in train})),
                "training_pulses": len(train), "training_samples": sum(len(p.current) for p in train),
                "training_median_resting_voltage_v": resting_voltage,
                "training_max_abs_current_a": training_max_current,
            })
            predictions = [
                (pulse, model.predict(pulse.time, pulse.current, pulse.reference)) for pulse in train + test
            ]
            figure_predictions[name] = predictions[len(train)][1]
            for trace in predictions:
                pulse, _ = trace
                for phase in PHASES:
                    per_pulse.append({
                        "nominal_ambient_c": temperature, "model": name, "split": pulse.split,
                        "cell_id": pulse.cell_id, "pulse_id": pulse.pulse_id, "phase": phase,
                        **phase_metrics([trace], phase),
                    })
            for phase in PHASES:
                metrics = phase_metrics(predictions[len(train):], phase)
                held_out_metrics.append({
                    "nominal_ambient_c": temperature, "model": name, "phase": phase,
                    "held_out_pulses": len(test), **metrics,
                })
                print(f"{temperature} deg C | {name:7} | {phase:9} | RMSE {metrics['rmse_mv']:.2f} mV"
                      f" | worst {metrics['worst_abs_error_mv']:.2f} mV at {metrics['worst_pulse_id']}"
                      f" +{metrics['worst_elapsed_s']:.3f} s")
        figure_traces[temperature] = (test[0], figure_predictions)

    with staged_outputs(PROCESSED_DIR) as folder:
        write_csv(folder / PARAMETERS_FILENAME, parameters)
        write_csv(folder / "hppc_voltage_pulse_metrics.csv", per_pulse)
        write_csv(folder / "hppc_voltage_held_out_metrics.csv", held_out_metrics)
        plot_held_out(folder / "hppc_voltage_held_out.png", figure_traces)
    print(f"Fit {len(training)} training pulses and evaluated {len(held_out)} held-out pulses.")


if __name__ == "__main__":
    main()
