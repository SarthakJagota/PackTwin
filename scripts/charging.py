"""Ideal full-capacity charging lower bounds for the Samsung pack designs."""

import argparse
from decimal import Decimal
from math import isfinite

from .pack_comparison import DESIGNS, SAMSUNG_50E, SAMSUNG_SOURCE, check_lfp_charger

DEFAULT_CHARGER_CURRENT_A = 16.0
CHARGE_TARGET_H = 2.5
SAMSUNG_MAX_CHARGE_A = 4.9  # Samsung SDI INR21700-50E V1.0, section 3.8.
CHARGE_LIMIT_URL = SAMSUNG_SOURCE.rsplit("; ", 1)[1]


def charge_lower_bound(design, charger_ceiling_a=DEFAULT_CHARGER_CURRENT_A):
    """Divide nominal pack Ah by the smaller charger and cell-side ceiling."""
    if design.cell != SAMSUNG_50E:
        raise ValueError("The cell-side charging limit is available for Samsung designs only.")
    if not isfinite(charger_ceiling_a) or charger_ceiling_a <= 0:
        raise ValueError("Charger current ceiling must be positive and finite.")
    capacity = design.parallel * Decimal(str(design.cell.capacity_ah))
    charger_ceiling = Decimal(str(charger_ceiling_a))
    cell_ceiling = design.parallel * Decimal(str(SAMSUNG_MAX_CHARGE_A))
    effective_ceiling = min(charger_ceiling, cell_ceiling)
    if charger_ceiling == cell_ceiling:
        governing_limit = "Both ceilings"
    elif charger_ceiling > cell_ceiling:
        governing_limit = "Cell-side ceiling"
    else:
        governing_limit = "Charger ceiling"
    ruled_out = capacity > effective_ceiling * Decimal(str(CHARGE_TARGET_H))
    return {
        "nominal_pack_ah": float(capacity), "charger_ceiling_a": float(charger_ceiling),
        "cell_ceiling_a": float(cell_ceiling), "effective_ceiling_a": float(effective_ceiling),
        "governing_limit": governing_limit, "lower_bound_h": float(capacity / effective_ceiling),
        "status": "Target ruled out under these assumptions" if ruled_out else "Target unconfirmed",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--charger-current", type=float, default=DEFAULT_CHARGER_CURRENT_A,
                        help="illustrative charger current ceiling in A (default: 16)")
    args = parser.parse_args()
    for design_id in ("B0", "A1"):
        try:
            row = charge_lower_bound(DESIGNS[design_id], args.charger_current)
        except ValueError as error:
            parser.error(str(error))
        print(f"{design_id} | {row['nominal_pack_ah']:.1f} Ah | {row['effective_ceiling_a']:.2f} A "
              f"({row['governing_limit']}) | {row['lower_bound_h']:.2f} h ideal minimum | {row['status']}")
    charger = check_lfp_charger()
    print(f"B2 | {charger['charger_voltage_v']:.2f} V vs {charger['full_charge_target_pack_v']:.2f} V "
          f"full-charge setpoint | {charger['charger_shortfall_v']:.2f} V short | charge duration unestimated")
    print(f"The {CHARGE_TARGET_H:g} h assessment assumes delivery of nominal pack Ah. CV taper can increase actual time.")


if __name__ == "__main__":
    main()
