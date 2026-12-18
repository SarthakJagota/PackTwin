"""Local, append-only design snapshots for the PackTwin demo."""

import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from uuid import uuid4

from .pack_comparison import (
    DESIGNS, INITIAL_SOC, LOAD_PROFILE, PROCESSED_DIR, ROUND_1, STRESS_R0_REDUCTION, TEMPERATURES,
    CellSpec, PackDesign, compare_current_sharing, estimate_design,
)
from .processed_outputs import staged_outputs

HISTORY_PATH = PROCESSED_DIR / "design_history.json"
SCHEMA_VERSION = 1
SAMSUNG_PRESETS = {DESIGNS[key].parallel: key for key in ("B0", "A1")}

DESIGN_FIELDS = {
    "series": "Series cells", "parallel": "Parallel cells per group", "model": "Cell model",
    "nominal_v": "Nominal cell voltage (V)", "capacity_ah": "Cell capacity (Ah)",
    "mass_g": "Cell mass (g)", "usable_dod": "Assumed usable depth of discharge",
}
SCENARIO_FIELDS = {
    "nominal_ambient_c": "Nominal setpoint", "stress": "Lower-R0 cell",
    "initial_soc": "Initial SOC", "load_profile": "Load profile", "r0_reduction": "Stress R0 reduction",
}


@dataclass(frozen=True)
class Scenario:
    nominal_ambient_c: int = TEMPERATURES[0]
    stress: bool = False
    initial_soc: float = INITIAL_SOC
    load_profile: tuple = LOAD_PROFILE
    r0_reduction: float = STRESS_R0_REDUCTION


@dataclass(frozen=True)
class Version:
    id: str
    name: str
    parent_id: str | None
    design: PackDesign
    scenario: Scenario | None
    sources: dict[str, str]


def _seed_versions():
    names = {"B0": "B0 · Baseline", "A1": "A1 · Extra parallel cell", "B2": "B2 · LFP alternative"}
    return {
        key: Version(key, names[key], None if key == "B0" else "B0", design,
                     None if key == "B2" else Scenario(), {
            "series": ROUND_1, "parallel": ROUND_1,
            **dict.fromkeys(("model", "nominal_v", "capacity_ah", "mass_g"), design.cell.source),
            "usable_dod": f"{ROUND_1}. Assumption.",
            **({
                "nominal_ambient_c": "Default of the fitted Stroebl nominal setpoints.",
                "stress": "Illustrative starting assumption of matched cells.",
                "initial_soc": "Illustrative starting condition for the 50% SOC cell fit.",
                "load_profile": "PackTwin illustrative load profile.",
                "r0_reduction": "Synthetic sensitivity assumption for one cell in one parallel group.",
            } if key != "B2" else {}),
        })
        for key, design in DESIGNS.items()
    }


def load_history(path=None):
    """Read immutable presets and user versions without modifying the file."""
    path = HISTORY_PATH if path is None else path
    versions = _seed_versions()
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return versions
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("The local design history is unreadable.") from error
    try:
        if snapshot["schema_version"] != SCHEMA_VERSION or not isinstance(snapshot["versions"], list):
            raise ValueError("unsupported history schema")
        for row in snapshot["versions"]:
            design = row["design"]
            scenario = dict(row["scenario"])
            scenario["load_profile"] = tuple(tuple(phase) for phase in scenario["load_profile"])
            version = Version(
                row["id"], row["name"], row["parent_id"],
                PackDesign(design["series"], design["parallel"], CellSpec(**design["cell"])),
                Scenario(**scenario), row["sources"],
            )
            if (version.id in versions or version.parent_id not in versions or not version.name.strip()
                    or not isinstance(version.sources, dict)):
                raise ValueError("invalid version or parent link")
            versions[version.id] = version
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ValueError("The local design history has an invalid version or schema.") from error
    return versions


@contextmanager
def _lock_history(path):
    # A separate file keeps the lock stable when the JSON is atomically replaced.
    with path.with_suffix(".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def save_branch(parent_id, name, parallel, nominal_ambient_c, stress, path=None):
    """Append a supported Samsung version. The selected parent stays immutable."""
    path = HISTORY_PATH if path is None else path
    name = name.strip()
    if not name:
        raise ValueError("Enter a name for the branch.")
    if parallel not in SAMSUNG_PRESETS or nominal_ambient_c not in TEMPERATURES or type(stress) is not bool:
        raise ValueError("Select a supported Samsung configuration and scenario.")

    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock_history(path):
        versions = load_history(path)
        parent = versions.get(parent_id)
        if parent is None or parent.design not in (DESIGNS["B0"], DESIGNS["A1"]) or parent.scenario is None:
            raise ValueError("Choose a supported Samsung version as the parent.")
        design = DESIGNS[SAMSUNG_PRESETS[parallel]]
        scenario = replace(parent.scenario, nominal_ambient_c=nominal_ambient_c, stress=stress)
        sources = parent.sources.copy()
        if parallel != parent.design.parallel:
            sources["parallel"] = "User-selected supported Samsung topology."
        scenario_sources = {
            "nominal_ambient_c": "User-selected fitted nominal setpoint from the Stroebl cell study.",
            "stress": "User-selected synthetic scenario. The switch applies a 20% lower R0 to one cell.",
        }
        for field, source in scenario_sources.items():
            if getattr(scenario, field) != getattr(parent.scenario, field):
                sources[field] = source
        branch = Version(uuid4().hex, name, parent_id, design, scenario, sources)
        versions[branch.id] = branch
        snapshot = {"schema_version": SCHEMA_VERSION, "versions": [
            asdict(version) for key, version in versions.items() if key not in DESIGNS
        ]}
        with staged_outputs(path.parent) as staging:
            (staging / path.name).write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return branch


def design_inputs(version):
    return {"series": version.design.series, "parallel": version.design.parallel, **asdict(version.design.cell)}


def compare_parent(version, parent):
    """Return differences and design estimates from the saved input snapshots."""
    before, after = design_inputs(parent), design_inputs(version)
    saved_before = asdict(parent.scenario) if parent.scenario is not None else {}
    saved_after = asdict(version.scenario) if version.scenario is not None else {}
    return {
        "before": estimate_design(parent.design), "after": estimate_design(version.design),
        "design_changes": [(field, before[field], after[field]) for field in DESIGN_FIELDS if before[field] != after[field]],
        "scenario_changes": [(field, saved_before.get(field), saved_after.get(field)) for field in SCENARIO_FIELDS
                             if saved_before.get(field) != saved_after.get(field)],
    }


def peak_current(version, scenario):
    """Evaluate a supported Samsung snapshot on the explicitly supplied shared scenario."""
    preset = SAMSUNG_PRESETS.get(version.design.parallel)
    if (preset is None or version.design != DESIGNS[preset]
            or scenario != Scenario(scenario.nominal_ambient_c, scenario.stress)):
        raise ValueError("This design or scenario is outside the supported Samsung simulation.")
    trace = compare_current_sharing(preset, scenario.nominal_ambient_c)
    case = "stress" if scenario.stress else "matched"
    return max(row[f"{case}_highest_cell_current_a"] for row in trace), any(row[f"{case}_extrapolation"] for row in trace)
