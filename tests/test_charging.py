import unittest

from scripts.charging import charge_lower_bound
from scripts.extract_samsung_charging import analyze_charge, extract_recording
from scripts.pack_comparison import DESIGNS


class ChargingTest(unittest.TestCase):
    def test_illustrative_charger_and_status_boundary(self):
        b0 = charge_lower_bound(DESIGNS["B0"], 16)
        a1 = charge_lower_bound(DESIGNS["A1"], 16)
        self.assertEqual(b0["lower_bound_h"], 2.45)
        self.assertAlmostEqual(a1["lower_bound_h"], 2.75625)
        self.assertEqual(b0["status"], "Target unconfirmed")
        self.assertEqual(a1["status"], "Target ruled out under these assumptions")
        at_target = charge_lower_bound(DESIGNS["B0"], 15.68)
        self.assertEqual(at_target["lower_bound_h"], 2.5)
        self.assertEqual(at_target["status"], "Target unconfirmed")

    def test_cell_ceiling_and_inapplicable_inputs(self):
        for key, ceiling in (("B0", 39.2), ("A1", 44.1)):
            result = charge_lower_bound(DESIGNS[key], 50)
            self.assertEqual(result["effective_ceiling_a"], ceiling)
            self.assertEqual(result["governing_limit"], "Cell-side ceiling")
            self.assertEqual(result["lower_bound_h"], 1)
            self.assertEqual(charge_lower_bound(DESIGNS[key], ceiling)["governing_limit"], "Both ceilings")
        with self.assertRaises(ValueError):
            charge_lower_bound(DESIGNS["B0"], 0)
        with self.assertRaises(ValueError):
            charge_lower_bound(DESIGNS["B2"], 16)

    def test_recorded_charge_and_ambiguous_run_detection(self):
        row, samples = extract_recording("TP_k01_01", 23)
        self.assertEqual(row["status"], "complete")
        self.assertEqual(row["step_sequence"], "0 -> 21 -> 0 -> 22")
        self.assertEqual(len(samples), 851)
        self.assertEqual({sample["step_type"] for sample in samples}, {"21"})
        self.assertEqual(samples[0]["elapsed_s"], "0.000")
        self.assertAlmostEqual(row["duration_h"], 2.34411, places=5)
        self.assertAlmostEqual(row["charge_ah"], 4.901687, places=5)
        self.assertAlmostEqual(row["preceding_discharge_end_voltage_v"], 2.501, places=3)
        self.assertAlmostEqual(row["preceding_rest_s"], 1500.106, places=3)
        self.assertEqual(analyze_charge([], [], {})[0], "missing")
        self.assertEqual(analyze_charge(["21", "0", "21"], [None, None], {})[0], "ambiguous")
        self.assertEqual(analyze_charge(["21"], [(0, [], samples[:1])], row.copy())[0], "incomplete")
