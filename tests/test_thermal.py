import unittest
from math import exp

import numpy as np

from scripts.pack_comparison import load_samsung_fit, simulate_samsung_pack
from scripts.thermal import (
    VALIDATION_STATUS, ThermalAssumptions, advance_temperature_c, compare_thermal_designs, electrical_heat_components_w,
)


class ThermalTest(unittest.TestCase):
    def test_zero_current_and_polarization_produce_no_heat(self):
        components = electrical_heat_components_w(0.0, 0.02, 0.0, 0.015)
        self.assertEqual(components, (0.0, 0.0))
        # The polarization resistor can dissipate stored energy during rest.
        self.assertAlmostEqual(sum(electrical_heat_components_w(0.0, 0.02, -0.03, 0.015)), 0.06)

    def test_cell_at_ambient_without_heat_stays_at_ambient(self):
        assumptions = ThermalAssumptions()
        self.assertEqual(advance_temperature_c(45.0, 0.0, 600.0, assumptions), 45.0)

    def test_increasing_resistance_increases_temperature_under_sustained_heat(self):
        heat_w, duration_s = 2.0, 600.0
        low = ThermalAssumptions(resistance_k_per_w=6.0)
        high = ThermalAssumptions(resistance_k_per_w=18.0)
        lower = advance_temperature_c(45.0, heat_w, duration_s, low)
        higher = advance_temperature_c(45.0, heat_w, duration_s, high)
        self.assertGreater(higher, lower)
        self.assertAlmostEqual(higher, 45 + 36 * (1 - exp(-duration_s / (18 * 65))))

    def test_reuses_the_electrical_state_and_flags_the_stress_run(self):
        fit = load_samsung_fit(45)
        electrical = simulate_samsung_pack("B0", fit, stress=True)
        peak_start = next(row for row in electrical if row.time_s == 25.0)
        self.assertAlmostEqual(peak_start.cell_r0_ohm[0, 0], 0.8 * fit.r0_ohm)
        self.assertLess(peak_start.polarization_voltage_v[0, 0], 0.0)
        summaries, traces = compare_thermal_designs(45, ThermalAssumptions(), stress=True)
        sample = next(row for row in traces if row["design_id"] == "B0" and row["time_s"] == 25.0
                      and row["cell_role"] == "Lower-R0 cell")
        self.assertAlmostEqual(sample["polarization_voltage_v"], peak_start.polarization_voltage_v[0, 0])
        self.assertAlmostEqual(sample["ohmic_heat_w"], peak_start.cell_discharge_a[0, 0] ** 2 * peak_start.cell_r0_ohm[0, 0])
        self.assertAlmostEqual(sample["polarization_heat_w"], peak_start.polarization_voltage_v[0, 0] ** 2 / fit.r1_ohm)
        self.assertTrue(sample["current_extrapolated"])
        for row in summaries:
            self.assertEqual(row["validation_status"], VALIDATION_STATUS)
            self.assertTrue(row["current_extrapolated"])
            self.assertGreater(row["peak_focal_temperature_c"], row["peak_peer_temperature_c"])
            self.assertLess(row["peak_modeled_temperature_c"], 55.0)
        self.assertGreater(summaries[0]["peak_modeled_heat_w"], summaries[1]["peak_modeled_heat_w"])

        matched, traces = compare_thermal_designs(45, ThermalAssumptions())
        np.testing.assert_allclose([row["peak_focal_temperature_c"] for row in matched],
                                   [row["peak_peer_temperature_c"] for row in matched])
        self.assertEqual([row["current_extrapolated"] for row in matched], [True, False])
        recovery = next(row for row in traces if row["time_s"] == 30.0)
        self.assertAlmostEqual(recovery["ohmic_heat_w"], 0.0, places=15)
        self.assertGreater(recovery["polarization_heat_w"], 0.0)
