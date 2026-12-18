"""Extract and check the Stroebl section-A CC–CV charge traces from the six ETs."""

import csv
from io import TextIOWrapper
from itertools import groupby
from math import fsum, isfinite
from pathlib import PurePosixPath
from statistics import median
from zipfile import BadZipFile, ZipFile

from .extract_hppc_50soc import PROCESSED_DIR, elapsed_ms
from .processed_outputs import staged_outputs
from .verify_samsung_50e import CELL_IDS, RAW_DIR, TEMPERATURES

CHARGE_STEP = "21"
CV_TARGET_V = 4.2
CUTOFF_A = 0.245
CC_TARGET_A = 2.45
SAMPLES_FILENAME = "samsung_charge_samples.csv"
SUMMARY_FILENAME = "samsung_charge_summary.csv"
SOURCE_COLUMNS = ("run_time", "step_type", "c_cur", "c_vol", "c_surf_temp", "amb_temp")
METADATA = ("cell_id", "nominal_ambient_c", "source_member")
SAMPLE_COLUMNS = (*METADATA, "elapsed_s", *SOURCE_COLUMNS)
SUMMARY_COLUMNS = (
    *METADATA, "status", "issue", "step_sequence", "samples", "start_run_time", "end_run_time",
    "duration_s", "duration_h", "charge_ah", "cc_level_a", "end_voltage_v", "end_current_a",
    "preceding_discharge_end_voltage_v", "preceding_discharge_end_current_a", "preceding_rest_s",
    "start_voltage_v", "max_sample_gap_s", "negative_current_samples", "min_current_a", "max_current_a",
    "max_voltage_v", "protocol_notes",
)


def read_charge_runs(source):
    reader = csv.DictReader(source, strict=True)
    headers = reader.fieldnames or ()
    if set(SOURCE_COLUMNS).difference(headers) or len(headers) != len(set(headers)):
        raise ValueError("Missing or duplicate source columns")
    codes, runs = [], []
    preceding = []
    for code, group in groupby(reader, key=lambda row: row["step_type"]):
        codes.append(code)
        if code == CHARGE_STEP:
            runs.append((len(codes) - 1, preceding, list(group)))
        preceding = list(group) if code == "0" and not runs else []
    return codes, runs


def _value(row, key):
    value = float(row[key])
    if not isfinite(value):
        raise ValueError(f"Nonfinite {key} measurement")
    return value


def analyze_charge(codes, runs, summary):
    if not runs:
        return "missing", "No step-21 charge", []
    if len(runs) != 1:
        return "ambiguous", f"Found {len(runs)} step-21 charge runs", []
    index, preceding, rows = runs[0]
    sequence = codes[max(index - 1, 0):index + 3]
    summary.update(step_sequence=" -> ".join(sequence), samples=len(rows))
    timestamps = [elapsed_ms(row["run_time"]) for row in rows]
    samples = [{**{key: summary[key] for key in METADATA},
                "elapsed_s": f"{(timestamp - timestamps[0]) / 1000:.3f}",
                **{key: row[key] for key in SOURCE_COLUMNS}} for timestamp, row in zip(timestamps, rows, strict=True)]
    current = [_value(row, "c_cur") for row in rows]
    voltage = [_value(row, "c_vol") for row in rows]
    gaps = [later - earlier for earlier, later in zip(timestamps, timestamps[1:])]
    if not gaps or min(gaps) <= 0:
        return "incomplete", "Missing samples or non-increasing charge timestamps", samples

    cc_samples = [amps for timestamp, amps, volts in zip(timestamps, current, voltage, strict=True)
                  if timestamp - timestamps[0] >= 10_000 and 3.2 <= volts < 4.15]
    notes = []
    if min(current) < 0:
        notes.append("Brief negative onset sample retained")
    peak_index = max(range(len(current)), key=current.__getitem__)
    if current[peak_index] > CC_TARGET_A + 0.05:
        notes.append("Current excursion near the CC-CV transition" if abs(voltage[peak_index] - CV_TARGET_V) <= 0.02
                     else "Current excursion above the CC plateau")
    summary.update(
        start_run_time=rows[0]["run_time"], end_run_time=rows[-1]["run_time"],
        duration_s=(timestamps[-1] - timestamps[0]) / 1000, duration_h=(timestamps[-1] - timestamps[0]) / 3_600_000,
        charge_ah=fsum((a + b) * gap for a, b, gap in zip(current, current[1:], gaps)) / 7_200_000,
        cc_level_a=median(cc_samples) if cc_samples else None,
        end_voltage_v=voltage[-1], end_current_a=current[-1], start_voltage_v=voltage[0],
        max_sample_gap_s=max(gaps) / 1000, negative_current_samples=sum(amps < 0 for amps in current),
        min_current_a=min(current), max_current_a=current[peak_index], max_voltage_v=max(voltage),
        protocol_notes="; ".join(notes),
    )
    if (max(gaps) > 10_100 or not cc_samples or abs(median(cc_samples) - CC_TARGET_A) > 0.1
            or abs(voltage[-1] - CV_TARGET_V) > 0.02 or not 0 < current[-1] <= CUTOFF_A):
        return "incomplete", "Charge gap, CC plateau, or CV endpoint failed validation", samples
    if sequence != ["0", CHARGE_STEP, "0", "22"]:
        return "ambiguous", "Expected rest, step-21 charge, rest, and step-22 discharge", samples

    # Table 1's preliminary discharge and pause share unlabeled step code 0.
    pre_current = [_value(row, "c_cur") for row in preceding]
    discharge_end = next((i for i in reversed(range(len(pre_current))) if abs(pre_current[i]) > 0.01), None)
    if discharge_end is None or discharge_end == len(pre_current) - 1:
        return "ambiguous", "Preliminary discharge and rest could not be separated", samples
    discharge_voltage = _value(preceding[discharge_end], "c_vol")
    rest_start = elapsed_ms(preceding[discharge_end + 1]["run_time"])
    rest_end = elapsed_ms(preceding[-1]["run_time"])
    rest_s = (timestamps[0] - rest_start) / 1000
    summary.update(preceding_discharge_end_voltage_v=discharge_voltage,
                   preceding_discharge_end_current_a=pre_current[discharge_end], preceding_rest_s=rest_s)
    if (not -CUTOFF_A <= pre_current[discharge_end] < -0.01 or min(pre_current) > -4.4
            or abs(discharge_voltage - 2.5) > 0.02 or not 1500 <= rest_s <= 1502
            or not rest_start < rest_end < timestamps[0] or timestamps[0] - rest_end > 1000):
        return "ambiguous", "Preliminary discharge cutoff or approximately 25-minute rest could not be verified", samples
    return "complete", "", samples


def extract_recording(cell_id, temperature):
    filename = f"{cell_id}_01_ET_T{temperature}.csv"
    summary = {"cell_id": cell_id, "nominal_ambient_c": temperature, "source_member": filename}
    samples = []
    try:
        with ZipFile(RAW_DIR / f"{cell_id}.zip") as archive:
            members = [name for name in archive.namelist() if PurePosixPath(name).name == filename]
            if not members:
                raise FileNotFoundError(f"Missing {filename} in ZIP")
            if len(members) > 1:
                return {**summary, "status": "ambiguous", "issue": "Multiple CSV members match"}, samples
            with TextIOWrapper(archive.open(members[0]), encoding="utf-8-sig", newline="") as source:
                codes, runs = read_charge_runs(source)
        status, issue, samples = analyze_charge(codes, runs, summary)
    except FileNotFoundError as error:
        status, issue = "missing", str(error)
    except (BadZipFile, OSError, TypeError, ValueError, csv.Error) as error:
        status, issue = "incomplete", str(error)
    return {**summary, "status": status, "issue": issue}, samples


def main():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    complete = 0
    with staged_outputs(PROCESSED_DIR) as staging:
        with (staging / SAMPLES_FILENAME).open("w", encoding="utf-8", newline="") as samples_file, (
            staging / SUMMARY_FILENAME
        ).open("w", encoding="utf-8", newline="") as summary_file:
            traces = csv.DictWriter(samples_file, SAMPLE_COLUMNS, lineterminator="\n")
            summaries = csv.DictWriter(summary_file, SUMMARY_COLUMNS, lineterminator="\n")
            traces.writeheader()
            summaries.writeheader()
            for cell_id in CELL_IDS:
                for temperature in TEMPERATURES:
                    row, samples = extract_recording(cell_id, temperature)
                    summaries.writerow(row)
                    traces.writerows(samples)
                    if row["status"] == "complete":
                        complete += 1
                        print(f"{cell_id} | {temperature} deg C nominal | {row['duration_h']:.4f} h | "
                              f"CC {row['cc_level_a']:.4f} A | end {row['end_voltage_v']:.4f} V / "
                              f"{row['end_current_a']:.4f} A | {row['charge_ah']:.4f} Ah | {row['samples']} samples")
                    else:
                        print(f"{cell_id} | {temperature} deg C nominal | {row['status']}: {row['issue']}")
    expected = len(CELL_IDS) * len(TEMPERATURES)
    print(f"Verified {complete}/{expected} complete section-A charge segments. See data/processed/.")
    return 0 if complete == expected else 1


if __name__ == "__main__":
    raise SystemExit(main())
