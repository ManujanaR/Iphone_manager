from contextlib import contextmanager
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

from docklane import device, parts


UDID = "00008110-000012345678901A"


@contextmanager
def mocked_readings(*responses):
    outputs = [
        response if isinstance(response, Exception) else plistlib.dumps(response).decode()
        for response in responses
    ]
    outputs.extend([plistlib.dumps({}).decode()] * 4)
    with (
        patch.object(device, "device_command", side_effect=outputs) as command,
        patch.object(parts, "class_battery_serial", return_value=(None, {}, [])),
    ):
        yield command


class PartsTests(unittest.TestCase):
    def test_current_report_marks_missing_and_conflicting_readings_unverifiable(self):
        with mocked_readings(
            {"IORegistry": {"BatterySerialNumber": "batt12345", "Serial": "OTHER12345"}},
            device.DeviceError("Unsupported"),
            [{"FrontCameraModuleSerialNumString": "FC001234"},
             {"FrontCameraModuleSerialNumString": "FC009999"},
             {"BackCameraModuleSerialNumString": b"RC001234\0"}],
        ):
            report = parts.report(UDID)
        self.assertIn(("Battery serial", "—", "BATT12345", "No reference"), report.rows)
        self.assertIn(("Display serial", "—", "Unavailable", "Unverifiable"), report.rows)
        self.assertIn(("Front camera serial", "—", "Unavailable", "Unverifiable"), report.rows)
        self.assertIn(("Rear camera serial", "—", "RC001234", "No reference"), report.rows)
        self.assertIn("Could not read hardware data for Display: Unsupported", report.notes)
        self.assertIn("Diagnostics returned conflicting serials for Front camera.", report.notes)

    def test_compare_reference_detects_equal_and_different_serials(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / "phone.parts-reference.json"
            with mocked_readings(
                {"BatterySerialNumber": "BATT12345"},
                {"raw-panel-serial-number": b"DISP12345\0"},
                {},
            ):
                parts.save_reference(UDID, reference)
            self.assertEqual(reference.stat().st_mode & 0o777, 0o600)
            with mocked_readings(
                {"BatterySerialNumber": "BATT54321"},
                {"raw-panel-serial-number": "DISP12345"},
                {},
            ):
                report = parts.report(UDID, reference)
            self.assertIn(("Battery serial", "BATT12345", "BATT54321", "Changed"), report.rows)
            self.assertIn(("Display serial", "DISP12345", "DISP12345", "Unchanged"), report.rows)
            self.assertIn(("Rear camera serial", "—", "Unavailable", "Unverifiable"), report.rows)

    def test_reject_reference_from_another_device_before_usb_reads(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / "phone.parts-reference.json"
            reference.write_text('{"version": 1, "device_id": "another-device", "parts": {}}')
            with patch.object(device, "device_command") as command:
                with self.assertRaisesRegex(device.DeviceError, "different iPhone"):
                    parts.report(UDID, reference)
            command.assert_not_called()

    def test_cancel_stops_part_queries(self):
        with mocked_readings(device.Cancelled("cancelled")) as command:
            with self.assertRaises(device.Cancelled):
                parts.report(UDID)
        self.assertEqual(command.call_count, 1)

    def test_empty_reference_explains_failed_and_empty_queries(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / "phone.parts-reference.json"
            with mocked_readings(device.DeviceError(f"No device found with udid {UDID}."), {}, {}):
                with self.assertRaises(device.DeviceError) as caught:
                    parts.save_reference(UDID, reference)
            message = str(caught.exception)
            self.assertIn("No device found", message)
            self.assertIn("Diagnostics returned no usable serial for Display.", message)
            self.assertNotIn(UDID, message)
            self.assertFalse(reference.exists())

    def test_battery_class_lookup_can_recover_a_serial_from_the_second_class(self):
        failure = device.DeviceError("No registry data for IOPMPowerSource.")
        battery = plistlib.dumps({"IORegistry": {"BatteryData": {"Serial": "BATT12345"}}})
        with patch.object(device, "run_tool", side_effect=[failure, battery.decode()]) as run:
            self.assertEqual(parts.class_battery_serial(UDID, None), ("BATT12345", {}, []))
        self.assertEqual([call.args[0][-1] for call in run.call_args_list],
                         ["IOPMPowerSource", "AppleSmartBatteryPack"])

    def test_device_fields_can_be_read_without_any_component_serials(self):
        with mocked_readings(
            {}, {}, {},
            {"ProductType": "iPhone14,2", "ProductVersion": "26.2"},
            {"TotalDiskCapacity": 256_000_000_000},
        ):
            report = parts.report(UDID)
        self.assertIn(("Model identifier", "—", "iPhone14,2", "No reference"), report.rows)
        self.assertIn(("Storage capacity", "—", "256.0 GB", "No reference"), report.rows)
        self.assertIn(("Battery serial", "—", "Unavailable", "Unverifiable"), report.rows)

    def test_model_number_uses_targeted_query_when_missing_from_bulk_info(self):
        with mocked_readings(
            {}, {}, {}, {"ModelNumber": "MLVP3"}, {}, "A2638", {},
        ) as command:
            report = parts.report(UDID)
        command.assert_any_call("ideviceinfo", UDID, "-x", "-k", "RegulatoryModelNumber", cancel=None)
        self.assertIn(("Model number (A-number)", "—", "A2638", "No reference"), report.rows)
        self.assertIn(("Sales model", "—", "MLVP3", "No reference"), report.rows)

    def test_model_number_falls_back_to_registry_and_keeps_camera_sources_separate(self):
        with mocked_readings(
            {}, {"regulatory-model-number": b"A2638\0"}, {}, {"ModelNumber": "MLVP3"}, {},
            "unknown", {"MobileGestalt": {"FrontFacingCameraModuleSerialNumber": "FRONT12345"}},
        ):
            report = parts.report(UDID)
        self.assertIn(("Model number (A-number)", "—", "A2638", "No reference"), report.rows)
        self.assertIn(("Front camera serial", "—", "Unavailable", "Unverifiable"), report.rows)
        self.assertIn(("Front camera serial (iOS-reported)", "—", "FRONT12345", "No reference"), report.rows)

    def test_reference_compares_device_identifiers_without_saving_mutable_values(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / "phone.parts-reference.json"
            with mocked_readings(
                {}, {}, {}, {"SerialNumber": "DEVICE111", "RegulatoryModelNumber": "A2638",
                             "MLBSerialNumber": "BOARD333", "DeviceName": "Old name"}, {}, {},
            ):
                parts.save_reference(UDID, reference)
            self.assertNotIn("Old name", reference.read_text())
            with mocked_readings(
                {}, {}, {}, {"SerialNumber": "DEVICE222", "RegulatoryModelNumber": "A2638",
                             "MLBSerialNumber": "BOARD333", "DeviceName": "New name"}, {}, {},
            ):
                report = parts.report(UDID, reference)
            self.assertIn(("Device serial", "DEVICE111", "DEVICE222", "Changed"), report.rows)
            self.assertIn(("Model number (A-number)", "A2638", "A2638", "Unchanged"), report.rows)
            self.assertIn(("Logic board serial", "BOARD333", "BOARD333", "Unchanged"), report.rows)
            self.assertIn(("Device name", "—", "New name", "Read"), report.rows)

    def test_legacy_reference_still_compares_battery(self):
        with tempfile.TemporaryDirectory() as folder:
            reference = Path(folder) / "phone.parts-reference.json"
            reference.write_text(f'{{"version": 1, "device_id": "{UDID}", "parts": {{"battery": "BATT12345"}}}}')
            with mocked_readings({"BatterySerialNumber": "BATT12345"}, {}, {}):
                report = parts.report(UDID, reference)
        self.assertIn(("Battery serial", "BATT12345", "BATT12345", "Unchanged"), report.rows)

    def test_report_keeps_battery_statistics_when_the_serial_is_unavailable(self):
        with mocked_readings(
            {"CycleCount": 0, "MaximumCapacityPercent": 93, "DesignCapacity": 3095}, {}, {},
        ):
            report = parts.report(UDID)
        self.assertIn(("Battery charge cycles", "—", "0", "Read"), report.rows)
        self.assertIn(("Battery maximum capacity", "—", "93%", "Read"), report.rows)
        self.assertIn(("Battery design capacity", "—", "3095 mAh", "Read"), report.rows)
        self.assertIn(("Battery serial", "—", "Unavailable", "Unverifiable"), report.rows)

    def test_save_html_escapes_device_data_and_preserves_existing_files(self):
        with mocked_readings({}, {}, {}, {"DeviceName": "<Phone & accessories>"}):
            report = parts.report(UDID)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "docklane-verification.html"
            parts.save_report(report, path)
            html = path.read_text()
            self.assertIn("Saved reference", html)
            self.assertIn("&lt;Phone &amp; accessories&gt;", html)
            self.assertNotIn("<Phone & accessories>", html)
            self.assertNotIn(UDID, html)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                parts.save_report(report, path)
            self.assertEqual(path.read_text(), html)
