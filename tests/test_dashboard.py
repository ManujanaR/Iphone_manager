import unittest
from unittest.mock import patch

from docklane import dashboard, parts


UDID = "00008110-000012345678901A"


class DashboardTests(unittest.TestCase):
    def test_dashboard_distinguishes_charge_health_and_storage(self):
        fields = {
            "DeviceName": "Test iPhone", "RegulatoryModelNumber": "A2638",
            "TotalDiskCapacity": 256_000_000_000, "TotalDataCapacity": 250_000_000_000,
            "TotalDataAvailable": 50_000_000_000,
        }
        with (
            patch.object(parts, "reported_device_fields", return_value=fields),
            patch.object(parts, "read_payload", return_value={
                "BatteryCurrentCapacity": 42, "BatteryIsCharging": False,
            }),
            patch.object(parts, "read_parts", return_value=(
                {"battery": "BATTERY123"}, {"MaximumCapacityPercent": 89, "CycleCount": 0}, [], None,
            )) as read_parts,
        ):
            result = dashboard.overview(UDID)
        read_parts.assert_called_once_with(UDID, None, battery_only=True)
        self.assertEqual(result.title, "Test iPhone")
        self.assertEqual(dict(result.device)["Model number (A-number)"], "A2638")
        self.assertEqual(dict(result.battery)["Maximum capacity"], "89%")
        self.assertEqual(dict(result.battery)["Charge cycles"], "0")
        self.assertEqual(dict(result.battery)["Charging"], "No")
        self.assertEqual(result.charge, 0.42)
        self.assertEqual(result.storage_used, 0.8)

    def test_dashboard_omits_progress_when_readings_are_invalid(self):
        with (
            patch.object(parts, "reported_device_fields", return_value={
                "TotalDataCapacity": 10, "TotalDataAvailable": 11,
            }),
            patch.object(parts, "read_payload", return_value={"BatteryCurrentCapacity": True}),
            patch.object(parts, "read_parts", return_value=({}, {}, [], None)),
        ):
            result = dashboard.overview(UDID)
        self.assertIsNone(result.charge)
        self.assertIsNone(result.storage_used)
