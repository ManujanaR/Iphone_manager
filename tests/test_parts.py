from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

from docklane import device, parts


UDID = "00008110-000012345678901A"


def mocked_readings(*responses):
    outputs = [
        response if isinstance(response, Exception) else plistlib.dumps(response).decode()
        for response in responses
    ]
    return patch.object(device, "device_command", side_effect=outputs)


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
        self.assertIn("Battery: BATT12345 — Unverifiable", report)
        self.assertIn("Display: Unavailable — Unverifiable", report)
        self.assertIn("Front camera: Unavailable — Unverifiable", report)
        self.assertIn("Rear camera: RC001234 — Unverifiable", report)
        self.assertIn("Could not read hardware data for Display: Unsupported", report)
        self.assertIn("Diagnostics returned conflicting serials for Front camera.", report)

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
            self.assertIn("Battery: BATT54321 — Differs from reference", report)
            self.assertIn("Display: DISP12345 — Matches reference", report)
            self.assertIn("Rear camera: Unavailable — Unverifiable", report)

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
