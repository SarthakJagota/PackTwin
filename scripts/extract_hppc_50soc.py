"""Extract the 50% SOC discharge and recovery samples from the Samsung 50E ETs."""

import csv
import re
from dataclasses import dataclass
from io import TextIOWrapper
from itertools import groupby
from math import isfinite
from pathlib import PurePosixPath
from statistics import median
from zipfile import BadZipFile, ZipFile

from .processed_outputs import staged_outputs
from .verify_samsung_50e import RAW_DIR, REQUIRED_FIELDS, TEMPERATURES

PROCESSED_DIR = RAW_DIR.parent / "processed"
SAMPLES_FILENAME = "hppc_50soc_samples.csv"
SUMMARY_FILENAME = "hppc_50soc_summary.csv"
SPLITS = {"TP_k01_01": "train", "TP_k01_02": "train", "TP_k01_03": "held_out"}
PULSE_STEPS = (("5012", "5014"), ("5022", "5024"), ("5032", "5034"))
DISCHARGE_STEPS = {pulse_step for pulse_step, _ in PULSE_STEPS}
SAMPLES_PER_PHASE = 1503  # Observed in the six check-ups, not specified by the protocol.
REST_LOOKBACK_MS = 30_000
REST_ONSET_GUARD_MS = 100
REST_CURRENT_LIMIT_A = 0.010
MIN_REST_SAMPLES = 3
RUN_TIME = re.compile(r"([0-9]+):([0-5][0-9]):([0-5][0-9])\.([0-9]{3})")
METADATA = ("cell_id", "nominal_ambient_c", "split", "pulse_id")
MEASUREMENTS = tuple(REQUIRED_FIELDS.values())
SAMPLE_COLUMNS = (*METADATA, "phase", "elapsed_s", *MEASUREMENTS)
SUMMARY_COLUMNS = (
    *METADATA, "pulse_step_type", "recovery_step_type", "pulse_current_a",
    "pulse_min_current_a", "pulse_duration_s", "recovery_duration_s",
    "pulse_samples", "recovery_samples", "status", "issue",
    "baseline_status", "baseline_issue", "baseline_voltage_v", "baseline_samples",
    "baseline_first_run_time", "baseline_last_run_time", "baseline_last_voltage_v",
    "baseline_max_abs_current_a",
)


@dataclass
class Segment:
    rows: list[dict[str, str]]
    next_step: str | None = None
    next_run_time: str | None = None
    baseline: dict | None = None


def elapsed_ms(run_time):
    match = RUN_TIME.fullmatch(run_time)
    if match is None:
        raise ValueError(f"invalid elapsed run_time {run_time!r}")
    hours, minutes, seconds, milliseconds = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + milliseconds


def resting_reference(rows, pulse_start):
    """Use stable zero-current samples from the immediately preceding code-0 step."""
    try:
        start_ms = elapsed_ms(pulse_start)
        previous_ms = start_ms
        selected = []
        for row in reversed(rows):
            timestamp = elapsed_ms(row["run_time"])
            if timestamp >= previous_ms:
                raise ValueError("rest timestamps do not strictly precede the pulse in order")
            previous_ms = timestamp
            gap = start_ms - timestamp
            if gap > REST_LOOKBACK_MS:
                break
            current = float(row["c_cur"])
            if not isfinite(current) or abs(current) > REST_CURRENT_LIMIT_A:
                raise ValueError("pre-pulse rest contains current outside the near-zero limit")
            if gap >= REST_ONSET_GUARD_MS:
                voltage = float(row["c_vol"])
                if not isfinite(voltage):
                    raise ValueError("non-finite pre-pulse rest voltage")
                selected.append((row, voltage, abs(current)))
        if len(selected) < MIN_REST_SAMPLES:
            raise ValueError(f"fewer than {MIN_REST_SAMPLES} eligible pre-pulse rest samples")
    except (TypeError, ValueError) as error:
        return {"baseline_status": "missing", "baseline_issue": str(error)}

    latest = selected[0][0]
    return {
        "baseline_status": "valid",
        "baseline_voltage_v": median(voltage for _, voltage, _ in selected),
        "baseline_samples": len(selected),
        "baseline_first_run_time": selected[-1][0]["run_time"],
        "baseline_last_run_time": latest["run_time"],
        "baseline_last_voltage_v": latest["c_vol"],
        "baseline_max_abs_current_a": max(current for _, _, current in selected),
    }


def read_segments(archive, filename):
    matches = [
        member for member in archive.infolist()
        if PurePosixPath(member.filename).name == filename and not member.is_dir()
    ]
    if not matches:
        raise FileNotFoundError(f"missing ZIP member {filename}")
    if len(matches) > 1:
        raise ValueError(f"ambiguous ZIP member {filename}: {len(matches)} matches")

    segments = {code: [] for pair in PULSE_STEPS for code in pair}
    with archive.open(matches[0]) as raw, TextIOWrapper(raw, encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        headers = reader.fieldnames or []
        missing = set(MEASUREMENTS).difference(headers)
        if missing:
            raise ValueError(f"missing CSV columns: {', '.join(sorted(missing))}")
        if len(headers) != len(set(headers)):
            raise ValueError("ambiguous CSV columns: duplicate headers")

        def step_type(row):
            if None in row or None in row.values():
                raise ValueError(f"malformed CSV row at line {reader.line_num}")
            return row["step_type"].strip()

        previous = None
        preceding_rest = ()
        for code, group in groupby(reader, key=step_type):
            first = next(group)
            if previous is not None:
                previous.next_step = code
                previous.next_run_time = first["run_time"]
            previous = None
            if code in segments:
                previous = Segment([first, *group])
                if code in DISCHARGE_STEPS:
                    previous.baseline = resting_reference(preceding_rest, first["run_time"])
                segments[code].append(previous)
            preceding_rest = [first, *group] if code == "0" else ()
    return segments


def evaluate_pair(pulse_runs, recovery_runs, summary):
    if len(pulse_runs) > 1 or len(recovery_runs) > 1:
        return "ambiguous", f"found {len(pulse_runs)} discharge and {len(recovery_runs)} recovery runs", ()
    if not pulse_runs and not recovery_runs:
        return "missing", "discharge and recovery codes absent", ()
    if not pulse_runs:
        return "incomplete", "discharge code absent", ()
    if not recovery_runs:
        return "incomplete", "recovery code absent", ()

    pulse, = pulse_runs
    recovery, = recovery_runs
    if pulse.next_step != summary["recovery_step_type"]:
        return "ambiguous", f"discharge is followed by {pulse.next_step!r} instead of its recovery", ()
    if recovery.next_run_time is None:
        return "incomplete", "no step boundary after recovery", ()

    try:
        pulse_times = [elapsed_ms(row["run_time"]) for row in pulse.rows]
        recovery_times = [elapsed_ms(row["run_time"]) for row in recovery.rows]
        recovery_end = elapsed_ms(recovery.next_run_time)
        pulse_currents = [float(row["c_cur"]) for row in pulse.rows]
        recovery_currents = [float(row["c_cur"]) for row in recovery.rows]
    except (TypeError, ValueError) as error:
        return "incomplete", f"invalid timestamp or current: {error}", ()

    times = pulse_times + recovery_times + [recovery_end]
    if any(right <= left for left, right in zip(times, times[1:])):
        return "ambiguous", "timestamps are not strictly increasing across the phases", ()
    if not all(isfinite(current) for current in pulse_currents + recovery_currents):
        return "incomplete", "non-finite current measurement", ()

    pulse_duration = recovery_times[0] - pulse_times[0]
    recovery_duration = recovery_end - recovery_times[0]
    pulse_current = median(pulse_currents)
    summary.update(
        pulse_current_a=f"{pulse_current:.6f}",
        pulse_min_current_a=f"{min(pulse_currents):.6f}",
        pulse_duration_s=f"{pulse_duration / 1000:.3f}",
        recovery_duration_s=f"{recovery_duration / 1000:.3f}",
    )
    if len(pulse.rows) != SAMPLES_PER_PHASE or len(recovery.rows) != SAMPLES_PER_PHASE:
        return "incomplete", f"expected {SAMPLES_PER_PHASE} samples in each phase for these recordings", ()
    if not all(30_000 <= duration <= 31_000 for duration in (pulse_duration, recovery_duration)):
        return "incomplete", "step duration outside the 30-31 s range for these recordings", ()
    if pulse_current >= 0 or any(current > 0 for current in pulse_currents) or any(recovery_currents):
        return "ambiguous", "current does not match discharge followed by a zero-current recovery", ()

    start = pulse_times[0]
    samples = []
    for phase, rows, timestamps in (
        ("discharge", pulse.rows, pulse_times), ("recovery", recovery.rows, recovery_times),
    ):
        for row, timestamp in zip(rows, timestamps):
            sample = {column: row[column] for column in MEASUREMENTS}
            if sample["amb_temp"].strip().lower() in ("", "nan"):
                sample["amb_temp"] = ""
            sample.update({column: summary[column] for column in METADATA})
            sample.update(phase=phase, elapsed_s=f"{(timestamp - start) / 1000:.3f}")
            samples.append(sample)
    return "complete", "", samples


def extract_recording(cell_id, nominal_ambient_c):
    filename = f"{cell_id}_01_ET_T{nominal_ambient_c}.csv"
    status = issue = ""
    try:
        with ZipFile(RAW_DIR / f"{cell_id}.zip") as archive:
            segments = read_segments(archive, filename)
    except FileNotFoundError as error:
        status, issue = "missing", str(error)
    except (BadZipFile, OSError, RuntimeError, ValueError, csv.Error) as error:
        status, issue = "invalid_input", str(error)

    for pulse_step, recovery_step in PULSE_STEPS:
        summary = {
            "cell_id": cell_id, "nominal_ambient_c": nominal_ambient_c, "split": SPLITS[cell_id],
            "pulse_id": f"{cell_id}_T{nominal_ambient_c}_{pulse_step}",
            "pulse_step_type": pulse_step, "recovery_step_type": recovery_step,
            "pulse_samples": 0, "recovery_samples": 0,
        }
        if issue:
            summary.update(status=status, issue=issue, baseline_status="unavailable")
            yield summary, ()
            continue

        pulse_runs = segments[pulse_step]
        recovery_runs = segments[recovery_step]
        summary["pulse_samples"] = sum(len(segment.rows) for segment in pulse_runs)
        summary["recovery_samples"] = sum(len(segment.rows) for segment in recovery_runs)
        if len(pulse_runs) == 1:
            summary.update(pulse_runs[0].baseline)
        else:
            summary.update(baseline_status="unavailable", baseline_issue="no unique discharge run")
        pair_status, pair_issue, samples = evaluate_pair(pulse_runs, recovery_runs, summary)
        summary.update(status=pair_status, issue=pair_issue)
        yield summary, samples


def main():
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    outputs = (SAMPLES_FILENAME, SUMMARY_FILENAME)
    complete = sample_count = valid_baselines = 0
    expected = len(SPLITS) * len(TEMPERATURES) * len(PULSE_STEPS)
    with staged_outputs(PROCESSED_DIR) as staging:
        sample_path, summary_path = (staging / name for name in outputs)
        with sample_path.open("w", encoding="utf-8", newline="") as sample_file, summary_path.open(
            "w", encoding="utf-8", newline=""
        ) as summary_file:
            sample_writer = csv.DictWriter(sample_file, SAMPLE_COLUMNS, lineterminator="\n")
            summary_writer = csv.DictWriter(summary_file, SUMMARY_COLUMNS, lineterminator="\n")
            sample_writer.writeheader()
            summary_writer.writeheader()
            for cell_id in SPLITS:
                for temperature in TEMPERATURES:
                    recording_complete = 0
                    for summary, samples in extract_recording(cell_id, temperature):
                        summary_writer.writerow(summary)
                        sample_writer.writerows(samples)
                        sample_count += len(samples)
                        if summary["status"] == "complete":
                            recording_complete += 1
                            if summary["baseline_status"] == "valid":
                                valid_baselines += 1
                            else:
                                print(f"{summary['pulse_id']}: missing baseline ({summary['baseline_issue']})")
                        else:
                            print(f"{summary['pulse_id']}: {summary['status']} ({summary['issue']})")
                    complete += recording_complete
                    print(f"{cell_id} | {temperature} deg C | {recording_complete}/{len(PULSE_STEPS)} complete")
    print(f"Extracted {complete}/{expected} complete pulses and {sample_count:,} samples into data/processed/.")
    print(f"Verified {valid_baselines}/{complete} pre-pulse voltage references.")
    return 0 if complete == expected else 1


if __name__ == "__main__":
    raise SystemExit(main())
