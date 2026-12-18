import unittest
from collections import Counter

import numpy as np

from scripts.pack_comparison import compare_current_sharing
from scripts.pack_view import GROUP_VIEW, PACK_LAYOUT, SEGMENTS, pack_figure, peak_40a_frame


def figure_for(design, frame, case, view, group=1):
    return pack_figure(design, frame[f"{case}_cell_discharge_a"], group, view, stress=case == "stress",
                       training_limit=frame["max_training_current_magnitude_a"],
                       peak_current=frame[f"{case}_highest_cell_current_a"])


class PackViewTest(unittest.TestCase):
    def test_full_pack_contains_the_expected_cylinders_and_additions(self):
        for design, cell_count, added in (("B0", 104, 0), ("A1", 117, 13)):
            with self.subTest(design=design):
                frame = compare_current_sharing(design, 45, include_cells=True)[0]
                mesh = figure_for(design, frame, "matched", PACK_LAYOUT).data[0]
                cells = {tuple(values) for values in mesh.customdata}
                counts = Counter(values[0] for values in cells)
                self.assertEqual(set(counts), set(range(1, 14)))
                self.assertTrue(all(count == cell_count // 13 for count in counts.values()))
                self.assertEqual(len(cells), cell_count)
                self.assertEqual(len(mesh.i), cell_count * 4 * SEGMENTS)
                self.assertEqual(sum("Added in A1" in values[3] for values in cells), added)

    def test_close_up_uses_individual_solver_currents_and_conserves_group_current(self):
        trace = compare_current_sharing("A1", 45, include_cells=True)
        for case in ("matched", "stress"):
            with self.subTest(case=case):
                frame = peak_40a_frame(trace, case)
                self.assertEqual(frame["time_s"], 25.0)
                self.assertEqual(frame["pack_discharge_a"], 40.0)
                group = frame[f"{case}_cell_discharge_a"][0]
                mesh = figure_for("A1", frame, case, GROUP_VIEW).data[0]
                cells = {values[1]: (values[2], values[3]) for values in mesh.customdata}
                self.assertEqual(set(cells), set(range(1, 10)))
                np.testing.assert_allclose([cells[pos][0] for pos in range(1, 10)], group)
                self.assertAlmostEqual(sum(group), 40.0)
                self.assertAlmostEqual(float(np.mean(group)), 40 / 9)
                if case == "stress":
                    self.assertAlmostEqual(group[0], 5.2311130604)
                    self.assertIn("lower-R0", cells[1][1])
                else:
                    np.testing.assert_allclose(group, 40 / 9)
                    self.assertNotIn("lower-R0", cells[1][1])
