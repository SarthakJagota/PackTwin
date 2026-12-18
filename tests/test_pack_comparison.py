import unittest
from math import exp

import numpy as np

from scripts.pack_comparison import (
    DESIGNS, SamsungFit, check_lfp_charger, compare_designs, simulate_samsung_pack,
)


class PackComparisonTest(unittest.TestCase):
    fit = SamsungFit(45, 0.013, 0.012, 39.0, 3.73, 4.902)

    def test_round_one_arithmetic(self):
        expected = {
            "B0": (1849.848, 1664.8632, 7.228, -135.1368),
            "A1": (2081.079, 1872.9711, 8.1315, 72.9711),
            "B2": (2016.0, 1915.2, 14.805, 115.2),
        }
        actual = {
            row["design_id"]: (row["nominal_energy_wh"], row["estimated_usable_energy_wh"],
                               row["cell_only_mass_kg"], row["usable_energy_margin_wh"])
            for row in compare_designs()
        }
        self.assertEqual(expected, actual)

    def test_matched_cells_share_equally_and_follow_the_rc_step_response(self):
        for design_id in ("B0", "A1"):
            with self.subTest(design=design_id):
                design = DESIGNS[design_id]
                trace = simulate_samsung_pack(design_id, self.fit)
                self.assertEqual((trace[0].time_s, trace[-1].time_s), (0.0, 60.0))
                for sample in trace:
                    np.testing.assert_allclose(sample.cell_discharge_a,
                                               sample.pack_discharge_a / design.parallel, atol=1e-12)
                peak_start = next(row for row in trace if row.phase == "discharge_40a")
                self.assertEqual(25.0, peak_start.time_s)
                polarization_v = -self.fit.r1_ohm * (20.0 / design.parallel) * (1 - exp(-20.0 / self.fit.tau_s))
                expected_v = design.series * (self.fit.resting_voltage_v + polarization_v
                                              - self.fit.r0_ohm * (40.0 / design.parallel))
                self.assertAlmostEqual(peak_start.pack_voltage_v, expected_v, places=10)

    def test_stress_currents_balance_and_only_one_group_changes(self):
        for design_id in ("B0", "A1"):
            with self.subTest(design=design_id):
                parallel = DESIGNS[design_id].parallel
                trace = simulate_samsung_pack(design_id, self.fit, stress=True)
                for sample in trace:
                    currents = sample.cell_discharge_a
                    np.testing.assert_allclose(currents.sum(axis=1), sample.pack_discharge_a,
                                               atol=1e-10, rtol=0)
                    np.testing.assert_allclose(currents[1:], sample.pack_discharge_a / parallel, atol=1e-12)
                first_load = next(row for row in trace if row.phase == "discharge_20a")
                expected = 20.0 / (1 + 0.8 * (parallel - 1))
                self.assertAlmostEqual(first_load.cell_discharge_a[0, 0], expected, places=10)
                first_recovery = next(row for row in trace if row.phase == "recovery")
                self.assertGreater(np.max(np.abs(first_recovery.cell_discharge_a[0])), 0.0)

    def test_group_terminal_voltages_match_the_solved_branches(self):
        trace = simulate_samsung_pack("A1", self.fit, stress=True)
        frame = next(sample for sample in trace if sample.time_s == 25.0)
        branch_terminal_voltage = (self.fit.resting_voltage_v + frame.polarization_voltage_v
                                   - frame.cell_discharge_a * frame.cell_r0_ohm)
        expected = np.broadcast_to(frame.group_terminal_voltage_v[:, None], branch_terminal_voltage.shape)
        np.testing.assert_allclose(branch_terminal_voltage, expected, rtol=0, atol=1e-12)
        self.assertAlmostEqual(float(frame.group_terminal_voltage_v.sum()), frame.pack_voltage_v)
        self.assertGreater(frame.group_terminal_voltage_v[0], frame.group_terminal_voltage_v[1])

    def test_lfp_charger_check_is_specific_to_full_charge_voltage(self):
        result = check_lfp_charger()
        self.assertEqual(result["full_charge_target_pack_v"], 54.75)
        self.assertEqual(result["charger_shortfall_v"], 0.15)
        self.assertTrue(result["charger_voltage_mismatch"])
        self.assertFalse(check_lfp_charger(54.75)["charger_voltage_mismatch"])
        self.assertEqual(check_lfp_charger(55.0)["charger_voltage_status"], "above_full_charge_target")
        with self.assertRaises(ValueError):
            simulate_samsung_pack("B2", self.fit)
