import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.design_history import compare_parent, load_history, save_branch


class DesignHistoryTest(unittest.TestCase):
    def test_saved_versions_are_snapshots_and_keep_their_sources(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "design_history.json"
            seeds = load_history(path)
            self.assertEqual([seeds[key].parent_id for key in ("B0", "A1", "B2")], [None, "B0", "B0"])
            self.assertIsNone(seeds["B2"].scenario)

            first = save_branch("B0", "Courier 9P", 9, 45, True, path)
            second = save_branch(first.id, "Matched follow-up", 9, 45, False, path)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual([row["id"] for row in data["versions"]], [first.id, second.id])
            reopened = load_history(path)
            self.assertEqual(reopened["B0"], seeds["B0"])
            self.assertEqual(reopened[first.id], first)
            self.assertEqual(reopened[second.id].parent_id, first.id)
            self.assertEqual(first.scenario.initial_soc, 0.5)
            self.assertEqual(len(first.scenario.load_profile), 4)
            self.assertIn("User-selected", first.sources["parallel"])
            self.assertIn("synthetic", first.sources["stress"])
            comparison = compare_parent(reopened[first.id], reopened["B0"])
            self.assertEqual(comparison["design_changes"], [("parallel", 8, 9)])
            self.assertEqual(comparison["scenario_changes"], [("nominal_ambient_c", 23, 45), ("stress", False, True)])
            self.assertAlmostEqual(comparison["after"]["estimated_usable_energy_wh"] - comparison["before"]["estimated_usable_energy_wh"],
                                   208.1079)

    def test_concurrent_saves_keep_both_versions(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "design_history.json"
            with ThreadPoolExecutor(max_workers=2) as pool:
                saves = [pool.submit(save_branch, "B0", name, 9, 23, False, path) for name in ("Variant 1", "Variant 2")]
                saved = [job.result() for job in saves]
            self.assertTrue(all(load_history(path)[version.id] == version for version in saved))
