"""Verify the published initial check-ups for three Samsung 50E cells."""

import csv
from io import TextIOWrapper
from itertools import chain
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"
CELL_IDS = ("TP_k01_01", "TP_k01_02", "TP_k01_03")
TEMPERATURES = (23, 45)
REQUIRED_FIELDS = {
    "time": "run_time",
    "current": "c_cur",
    "voltage": "c_vol",
    "cell surface temperature": "c_surf_temp",
    "chamber temperature": "amb_temp",
    "test-step code": "step_type",
}


def verify_checkup(archive, cell_id, temperature):
    filename = f"{cell_id}_01_ET_T{temperature}.csv"
    print(f"  {cell_id} | {temperature} deg C | {filename}")
    matches = [
        member for member in archive.infolist()
        if PurePosixPath(member.filename).name == filename and not member.is_dir()
    ]
    if not matches:
        print("    Missing CSV")
        return False
    if len(matches) > 1:
        print(f"    Ambiguous CSV: {len(matches)} matching ZIP members")
        return False

    try:
        with archive.open(matches[0]) as raw, TextIOWrapper(
            raw, encoding="utf-8-sig", newline=""
        ) as source:
            first_line = source.readline()
            if not first_line.strip():
                raise ValueError("CSV has no header")
            try:
                delimiter = csv.Sniffer().sniff(first_line, delimiters=",;\t|").delimiter
            except csv.Error:
                delimiter = None

            reader = csv.reader(chain([first_line], source), delimiter=delimiter or ",", strict=True)
            headers = next(reader)
            chamber_header = REQUIRED_FIELDS["chamber temperature"]
            chamber_column = headers.index(chamber_header) if chamber_header in headers else None
            chamber_readings = 0
            row_count = 0
            for row in reader:
                if not row:
                    continue
                if len(row) != len(headers):
                    raise ValueError(f"line {reader.line_num} has {len(row)} fields, expected {len(headers)}")
                row_count += 1
                if chamber_column is not None and row[chamber_column].strip().lower() not in ("", "nan"):
                    chamber_readings += 1
    except (BadZipFile, OSError, RuntimeError, ValueError, csv.Error) as error:
        print(f"    CSV could not be verified: {error}")
        return False

    delimiter_label = repr(delimiter) if delimiter is not None else "undetermined"
    print(f"    Rows: {row_count:,} | Delimiter: {delimiter_label}")
    print(f"    Headers: {', '.join(headers)}")
    missing = []
    for field, column in REQUIRED_FIELDS.items():
        if column in headers:
            print(f"    {field} ({column}): present")
        else:
            print(f"    {field} ({column}): MISSING")
            missing.append(column)
    if chamber_column is not None:
        print(f"    Chamber temperature readings: {chamber_readings:,} of {row_count:,} populated")
    return not missing


def verify_archive(cell_id):
    path = RAW_DIR / f"{cell_id}.zip"
    print(path.name)
    try:
        with ZipFile(path) as archive:
            results = [verify_checkup(archive, cell_id, temp) for temp in TEMPERATURES]
    except (BadZipFile, OSError) as error:
        status = "Missing archive" if isinstance(error, FileNotFoundError) else "Unreadable archive"
        for temperature in TEMPERATURES:
            filename = f"{cell_id}_01_ET_T{temperature}.csv"
            print(f"  {cell_id} | {temperature} deg C | {filename} | {status}: {error}")
        return 0
    return sum(results)


def main():
    verified = sum(verify_archive(cell_id) for cell_id in CELL_IDS)
    expected = len(CELL_IDS) * len(TEMPERATURES)
    print(f"\nVerified {verified} of {expected} expected check-up CSVs.")
    return 0 if verified == expected else 1


if __name__ == "__main__":
    raise SystemExit(main())
