from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docklane import device, firmware


class FirmwareTests(unittest.TestCase):
    def test_manifest_check_does_not_start_restore_or_extract_files(self):
        manifest = {
            "ProductVersion": "26.2", "ProductBuildVersion": "23C55",
            "SupportedProductTypes": ["iPhone14,2", "iPhone14,2", "invalid"],
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "phone.ipsw"
            with ZipFile(path, "w") as archive:
                archive.writestr("BuildManifest.plist", plistlib.dumps(manifest))
            with patch.object(firmware.parts, "read_payload", return_value="iPhone14,2"):
                report = firmware.inspect_ipsw(path, "00008110-000012345678901A")
            self.assertEqual(list(Path(folder).iterdir()), [path])
        self.assertIn("Version: 26.2", report)
        self.assertIn("Build: 23C55", report)
        self.assertIn("Supported models: iPhone14,2\n", report)
        self.assertIn("The manifest lists the selected device model.", report)
        self.assertIn("Apple signing status: Not checked", report)

    def test_invalid_archive_returns_actionable_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "phone.ipsw"
            with ZipFile(path, "w") as archive:
                archive.writestr("BuildManifest.plist", "invalid manifest")
            with self.assertRaisesRegex(device.DeviceError, "valid BuildManifest"):
                firmware.inspect_ipsw(path, None)
