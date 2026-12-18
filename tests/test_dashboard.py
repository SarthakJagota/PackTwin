import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pyarrow as pa
from streamlit.testing.v1 import AppTest

from scripts.design_history import load_history

APP_PATH = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def shown_metrics(app):
    return {metric.label: metric for metric in app.metric}


def held_out_table(app):
    return next(frame.value for frame in app.dataframe if "First-order RC (mV)" in frame.value.columns)


def pack_charts(app):
    return [chart for chart in app.get("vega_lite_chart")
            if json.loads(chart.proto.spec).get("title") in ("Cell current", "Pack voltage")]


class DashboardTest(unittest.TestCase):
    def test_current_sharing_controls_update_values(self):
        app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertEqual(shown_metrics(app)["Peak individual cell current"].value, "5.00 A")

        app.radio(key="sharing_design").set_value("A1").run()
        self.assertFalse(app.exception)
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Peak average cell current"].value, "4.44 A")
        self.assertEqual(metrics["Peak individual cell current"].value, "4.44 A")
        original_voltage = metrics["Pack voltage at 40 A onset"].value
        self.assertTrue(any("Within the training-current range" in item.value for item in app.info))

        app.radio(key="sharing_temperature").set_value(45).run()
        self.assertFalse(app.exception)
        self.assertNotEqual(shown_metrics(app)["Pack voltage at 40 A onset"].value, original_voltage)

        app.toggle(key="sharing_stress").set_value(True).run()
        self.assertFalse(app.exception)
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Peak average cell current"].value, "4.44 A")
        self.assertEqual(metrics["Peak individual cell current"].value, "5.23 A")
        self.assertEqual(metrics["Peak individual cell current"].delta, "+0.79 A vs matched")
        self.assertEqual(metrics["Training-range boundary"].value, "4.902 A")
        self.assertTrue(any("Model extrapolation" in warning.value for warning in app.warning))
        current_chart, voltage_chart = pack_charts(app)
        current, voltage = (json.loads(chart.proto.spec) for chart in (current_chart, voltage_chart))
        self.assertEqual(current["layer"][1]["encoding"]["x"]["scale"], voltage["encoding"]["x"]["scale"])
        current_data = pa.ipc.open_stream(current_chart.proto.data.data).read_all()
        voltage_data = pa.ipc.open_stream(voltage_chart.proto.data.data).read_all()
        self.assertAlmostEqual(current_data["Average cell"][500].as_py(), 4.44, places=2)
        self.assertAlmostEqual(current_data["Highest cell"][500].as_py(), 5.23, places=2)
        self.assertAlmostEqual(voltage_data["pack_voltage_v"][500].as_py(), 47.545, places=3)

    def test_pack_close_up_uses_the_selected_frame_and_current_case(self):
        app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        app.radio(key="sharing_design").set_value("A1")
        app.radio(key="sharing_temperature").set_value(45)
        app.radio(key="sharing_3d_view").set_value("Inspect parallel group")
        app.toggle(key="sharing_stress").set_value(True).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.selectbox(key="sharing_group").value, 1)
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Pack current at frame"].value, "40.00 A")
        self.assertEqual(metrics["Group average cell current"].value, "4.44 A")
        self.assertEqual(metrics["Group highest cell current"].value, "5.23 A")
        self.assertEqual(metrics["Group highest cell current"].delta, "+0.79 A vs matched")
        self.assertEqual(metrics["Group terminal voltage"].value, "3.6587 V")
        self.assertTrue(any("Highest-current cell · Position 1" in item.value for item in app.caption))
        self.assertTrue(any("Group extrapolation at this frame" in item.value for item in app.warning))
        app.selectbox(key="sharing_group").set_value(2).run()
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Group terminal voltage"].value, "3.6572 V")
        self.assertEqual(metrics["Group highest cell current"].value, "4.44 A")
        self.assertEqual(metrics["Group highest cell current"].delta, "+0.00 A vs matched")
        self.assertTrue(any("All 9 positions tied" in item.value for item in app.caption))
        app.slider(key="sharing_frame_time").set_value(10.0).run()
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Pack current at frame"].value, "20.00 A")
        self.assertEqual(metrics["Group terminal voltage"].value, "3.6948 V")
        current, voltage = (json.loads(chart.proto.spec) for chart in pack_charts(app))
        for rule in (current["layer"][-1], voltage["layer"][-1]):
            self.assertEqual(rule["data"]["values"][0]["time_s"], 10.0)
        app.slider(key="sharing_frame_time").set_value(0.0).run()
        self.assertEqual(shown_metrics(app)["Group highest cell current"].value, "0.00 A")
        app.button(key="sharing_jump_peak").click().run()
        self.assertEqual(app.slider(key="sharing_frame_time").value, 25.0)
        app.selectbox(key="sharing_group").set_value(1)
        app.toggle(key="sharing_stress").set_value(False).run()
        self.assertFalse(app.exception)
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Group highest cell current"].value, "4.44 A")
        self.assertEqual(metrics["Group terminal voltage"].value, "3.6572 V")
        self.assertFalse(any("Group extrapolation at this frame" in item.value for item in app.warning))

    def test_b2_charge_gap_and_evidence(self):
        app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        self.assertEqual([tab.label for tab in app.tabs],
                         ["Compare designs", "Current sharing", "Charging", "Thermal", "Model evidence", "Design history"])
        app.radio(key="inspect_design").set_value("A1").run()
        self.assertFalse(app.exception)
        self.assertTrue(any("+208.1 Wh" in item.value and "+0.90 kg" in item.value for item in app.markdown))
        app.radio(key="inspect_design").set_value("B2").run()
        self.assertFalse(app.exception)
        metrics = shown_metrics(app)
        self.assertEqual(metrics["Illustrative charger"].value, "54.60 V")
        self.assertEqual(metrics["Full-charge setpoint"].value, "54.75 V")
        self.assertEqual(metrics["Charger shortfall"].value, "0.15 V")
        self.assertEqual(metrics["Pack temperature"].value, "Pending")
        self.assertEqual(metrics["Charging time"].value, "Pending")
        self.assertEqual(len(app.get("image")), 1)
        rmse = held_out_table(app)
        self.assertEqual(rmse["First-order RC (mV)"].tolist(), ["2.02", "2.08", "1.53", "1.27"])
        self.assertEqual(rmse["R0 only (mV)"].tolist(), ["10.48", "25.37", "7.11", "17.39"])

    def test_unreadable_figure_leaves_metrics_and_dashboard_available(self):
        read_bytes = Path.read_bytes

        def read_with_denied_figure(path):
            if path.name == "hppc_voltage_held_out.png":
                raise PermissionError("Access denied")
            return read_bytes(path)

        with patch.object(Path, "read_bytes", read_with_denied_figure):
            app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("held-out figure could not be read" in item.value for item in app.warning))
        self.assertEqual(len(app.get("image")), 0)
        self.assertEqual(held_out_table(app)["First-order RC (mV)"].tolist(), ["2.02", "2.08", "1.53", "1.27"])
        self.assertEqual(len(pack_charts(app)), 2)

        app.run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.get("image")), 1)

    def test_save_reopen_and_compare_design_branch(self):
        with TemporaryDirectory() as directory, patch("scripts.design_history.HISTORY_PATH", Path(directory) / "design_history.json"):
            app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
            self.assertEqual(app.selectbox(key="history_version").value, "B0")
            app.text_input(key="branch_name_B0").set_value("Courier 9P")
            app.radio(key="branch_parallel_B0").set_value(9)
            app.radio(key="branch_temp_B0").set_value(45)
            app.toggle(key="branch_stress_B0").set_value(True)
            next(button for button in app.button if button.label == "Save branch").click().run()
            self.assertFalse(app.exception)
            saved = load_history()
            branch = next(version for version in saved.values() if version.name == "Courier 9P")
            self.assertEqual(app.selectbox(key="history_version").value, branch.id)
            self.assertEqual(saved["B0"].design.parallel, 8)
            self.assertEqual(branch.parent_id, "B0")

            restarted = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
            restarted.selectbox(key="history_version").set_value(branch.id).run()
            self.assertFalse(restarted.exception)
            self.assertEqual(restarted.radio(key=f"compare_temp_{branch.id}").value, 45)
            self.assertTrue(restarted.toggle(key=f"compare_stress_{branch.id}").value)
            metrics = shown_metrics(restarted)
            self.assertEqual(metrics["Estimated usable energy"].delta, "+208.1 Wh vs parent")
            self.assertEqual(metrics["Margin to 1.8 kWh"].value, "+73.0 Wh")
            self.assertEqual(metrics["Cell-only mass"].delta, "+0.90 kg vs parent")
            self.assertEqual(metrics["Parent ideal minimum"].value, "2.45 h")
            self.assertEqual(metrics["Version ideal minimum"].value, "2.76 h")
            self.assertEqual(metrics["Parent peak cell current"].value, "5.87 A")
            self.assertEqual(metrics["Version peak cell current"].value, "5.23 A")
            self.assertTrue(any("Parent, Saved version exceeded" in item.value for item in restarted.warning))
            self.assertTrue(any("Saved scenario differences" in item.value for item in restarted.markdown))

            restarted.toggle(key=f"compare_stress_{branch.id}").set_value(False).run()
            self.assertEqual(shown_metrics(restarted)["Version peak cell current"].value, "4.44 A")
            self.assertTrue(load_history()[branch.id].scenario.stress)
            restarted.number_input(key="charger_current_a").set_value(50.0).run()
            self.assertFalse(restarted.exception)
            self.assertEqual(shown_metrics(restarted)["Parent ideal minimum"].value, "1.00 h")
            self.assertEqual(shown_metrics(restarted)["Version ideal minimum"].value, "1.00 h")
            restarted.selectbox(key="history_version").set_value("B0").run()
            self.assertEqual(restarted.radio(key="branch_parallel_B0").value, 8)

    def test_charging_assessment_and_measured_traces(self):
        app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertEqual(shown_metrics(app)["B0 ideal minimum"].value, "2.45 h")
        self.assertEqual(shown_metrics(app)["A1 ideal minimum"].value, "2.76 h")
        self.assertTrue(any("Target unconfirmed" in item.value for item in app.markdown))
        self.assertTrue(any("Target ruled out under these assumptions" in item.value for item in app.markdown))
        self.assertTrue(any("0.15 V short" in item.value for item in app.markdown))
        for temperature, durations in ((23, ["2.344", "2.320", "2.360"]), (45, ["2.206", "2.177", "2.213"])):
            app.radio(key="charging_temperature").set_value(temperature).run()
            self.assertFalse(app.exception)
            measured = next(frame.value for frame in app.dataframe if "Measured (h)" in frame.value.columns)
            self.assertEqual(measured["Measured (h)"].tolist(), durations)
            charging_charts = [chart for chart in app.get("vega_lite_chart")
                               if json.loads(chart.proto.spec).get("title") in ("Cell current (A)", "Cell voltage (V)")]
            self.assertEqual(len(charging_charts), 2)

    def test_thermal_screen_shows_separate_quantities_and_status(self):
        app = AppTest.from_file(str(APP_PATH), default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Pack thermal target unverified" in item.value for item in app.warning))
        self.assertTrue(any("B0 5.869 A, A1 5.231 A" in item.value for item in app.warning))
        heat = next(frame.value for frame in app.dataframe if "Lower-R0 cell peak (W)" in frame.value.columns)
        temperature = next(frame.value for frame in app.dataframe if "Lower-R0 cell peak (°C)" in frame.value.columns)
        self.assertEqual(heat["Lower-R0 cell peak (W)"].tolist(), ["0.393", "0.312"])
        self.assertEqual(temperature["Lower-R0 cell peak (°C)"].tolist(), ["45.065", "45.052"])
        self.assertTrue(any("Both stayed below 55 °C in this run" in item.value for item in app.caption))
        charts = {spec["title"]: spec for chart in app.get("vega_lite_chart") if (spec := json.loads(chart.proto.spec))}
        heat_plot = charts["Estimated electrical heat"]["encoding"]["y"]
        temp_plot = charts["Illustrative temperature response"]["encoding"]["y"]
        self.assertEqual(heat_plot["field"], "irreversible_heat_w")
        self.assertEqual(temp_plot["field"], "illustrative_cell_temperature_c")
        self.assertGreater(temp_plot["scale"]["domain"][0], 44.9)

        app.toggle(key="thermal_stress").set_value(False).run()
        self.assertFalse(app.exception)
        heat = next(frame.value for frame in app.dataframe if "Cell 1 peak (W)" in frame.value.columns)
        self.assertEqual(heat["Cell 1 peak (W)"].tolist(), heat["Peer peak (W)"].tolist())

        app.number_input(key="thermal_initial").set_value(56.0).run()
        self.assertTrue(any("55 °C or higher in this run" in item.value for item in app.caption))
        self.assertTrue(any("Pack thermal target unverified" in item.value for item in app.warning))
