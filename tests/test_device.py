import io
from pathlib import Path
import plistlib
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

from docklane import device


UDID = "00008110-000012345678901A"


class DeviceTests(unittest.TestCase):
    def test_discovery_keeps_only_unique_device_ids(self):
        legacy = "a" * 40
        with patch.object(device, "run_tool", return_value=f"{UDID}\n{UDID}\nother\n{legacy}"):
            self.assertEqual(device.connected_devices(), [UDID, legacy])

    def test_pair_requires_validation_and_selected_device(self):
        with patch.object(device, "run_tool") as run:
            device.pair(UDID)
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ["idevicepair", "-u", UDID, "pair"],
                ["idevicepair", "-u", UDID, "validate"],
            ])
            with self.assertRaises(device.DeviceError):
                device.pair("--network")
            self.assertEqual(run.call_count, 2)

    def test_pair_error_surfaces_to_caller(self):
        with patch.object(device, "run_tool", side_effect=device.DeviceError("Trust declined")):
            with self.assertRaisesRegex(device.DeviceError, "Trust declined"):
                device.pair(UDID)

    def test_empty_device_selection_stops_before_running_a_tool(self):
        with patch.object(device, "run_tool") as run:
            for action in (device.pair, device.device_info):
                with self.subTest(action=action.__name__):
                    with self.assertRaisesRegex(device.DeviceError, "Select a connected USB device"):
                        action(None)
            run.assert_not_called()

    def test_screenshot_requires_image_data_before_publication(self):
        for contents in (b"\x89PNG\r\n\x1a\nfixture", b"invalid"):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as folder:
                def capture(_tool, udid, target, **kwargs):
                    self.assertEqual(udid, UDID)
                    Path(target + ".png").write_bytes(contents)

                with patch.object(device, "device_command", side_effect=capture):
                    if contents.startswith(b"\x89PNG"):
                        device.screenshot(UDID, folder)
                        image, = Path(folder).glob("screenshot-*/screenshot.png")
                        self.assertFalse(image.parent.name.endswith(".partial"))
                    else:
                        with self.assertRaisesRegex(device.DeviceError, "Incomplete output"):
                            device.screenshot(UDID, folder)
                        incomplete, = Path(folder).iterdir()
                        self.assertTrue(incomplete.name.endswith(".partial"))

    def test_log_export_publishes_a_private_archive_without_extracting_it(self):
        with tempfile.TemporaryDirectory() as folder:
            def capture(*arguments, **options):
                self.assertEqual(arguments[:3], ("idevicesyslog", UDID, "--start-time"))
                self.assertTrue(arguments[3].isdigit())
                self.assertEqual(arguments[4:7], ("--size-limit", "8388608", "archive"))
                with tarfile.open(arguments[-1], mode="w") as archive:
                    stream = io.BytesIO(b"fixture log")
                    nested = tarfile.TarInfo("fixture.log")
                    nested.size = len(stream.getbuffer())
                    archive.addfile(nested, stream)

            with patch.object(device, "device_command", side_effect=capture):
                device.export_device_logs(UDID, folder)
            output, = Path(folder).iterdir()
            self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            self.assertEqual([item.name for item in output.iterdir()], ["device-logs.tar"])

    def test_device_info_limits_output_to_intended_fields(self):
        raw = plistlib.dumps({"DeviceName": "Test iPhone", "SerialNumber": "test-secret"})
        with patch.object(device, "run_tool", return_value=raw.decode()):
            result = device.device_info(UDID)
        self.assertIn("Test iPhone", result)
        self.assertIn("Unavailable", result)
        self.assertNotIn("test-secret", result)

    def test_storage_shows_unavailable_fields_without_inventing_values(self):
        with patch.object(device, "run_tool", side_effect=["2147483648", "", "0"]):
            report = device.storage_info(UDID)
        self.assertIn("Device capacity: 2.0 GiB", report)
        self.assertIn("Data volume capacity: Unavailable", report)
        self.assertIn("Available data space: 0.0 GiB", report)

    def test_diagnostics_requests_an_explicit_type(self):
        with patch.object(device, "run_tool", return_value="report") as run:
            self.assertEqual(device.diagnostics(UDID), "report")
        run.assert_called_once_with(
            ["idevicediagnostics", "-u", UDID, "diagnostics", "All"],
            cancel=None, timeout=45,
        )

    def test_backup_requires_finished_manifest_before_publication(self):
        for snapshot in ("finished", "incomplete"):
            with self.subTest(snapshot=snapshot), tempfile.TemporaryDirectory() as folder:
                def fake_backup(arguments, **kwargs):
                    self.assertEqual(arguments[:4], ["idevicebackup2", "-u", UDID, "backup"])
                    target = Path(arguments[-1]) / UDID
                    target.mkdir()
                    (target / "Status.plist").write_bytes(
                        plistlib.dumps({"SnapshotState": snapshot})
                    )

                with patch.object(device, "run_tool", side_effect=fake_backup):
                    if snapshot == "finished":
                        self.assertIn("Saved", device.backup(UDID, folder))
                    else:
                        with self.assertRaisesRegex(device.DeviceError, "Incomplete output"):
                            device.backup(UDID, folder)

                snapshot_directory, = Path(folder).iterdir()
                self.assertEqual(snapshot_directory.name.endswith(".partial"),
                                 snapshot != "finished")

    def test_disconnected_backup_preserves_existing_backups(self):
        with tempfile.TemporaryDirectory() as folder:
            existing = Path(folder) / "backup-existing"
            existing.mkdir()
            with patch.object(device, "run_tool", side_effect=device.DeviceError("Disconnected")):
                with self.assertRaisesRegex(device.DeviceError, "Disconnected"):
                    device.backup(UDID, folder)
            self.assertTrue(existing.is_dir())
            self.assertEqual(len(list(Path(folder).glob("*.partial"))), 1)

    def test_export_never_follows_device_symlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "device"
            source.mkdir()
            (source / "photo.HEIC").write_bytes(b"test photo")
            (source / "linked").symlink_to(root)
            device.copy_media(source, root / "output", None)
            self.assertEqual((root / "output" / "photo.HEIC").read_bytes(), b"test photo")
            self.assertFalse((root / "output" / "linked").exists())

    def test_export_mounts_readonly_and_unmounts_after_failed_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch.object(device.shutil, "which", return_value="/usr/bin/fusermount3"),
                patch.object(device.os.path, "ismount", return_value=True),
                patch.object(device, "run_tool") as run,
                patch.object(device, "copy_media", side_effect=OSError("Disconnected")),
            ):
                with self.assertRaisesRegex(device.DeviceError, "Disconnected"):
                    device.export_media(UDID, folder, photos_only=False)

            mount, unmount = [call.args[0] for call in run.call_args_list]
            self.assertEqual(mount[:-1], ["ifuse", "-u", UDID, "-o", "ro"])
            self.assertEqual(unmount, ["/usr/bin/fusermount3", "-u", mount[-1]])
            self.assertEqual(len(list(Path(folder).glob("*.partial"))), 1)

    def test_cancel_signals_a_running_tool(self):
        cancel = threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            ready = Path(folder) / "ready"
            timer = threading.Thread(target=lambda: self.wait_until_ready(ready, cancel), daemon=True)
            timer.start()
            program = (
                "import pathlib, signal, sys; "
                "signal.signal(signal.SIGINT, lambda *args: sys.exit(0)); "
                "pathlib.Path(sys.argv[1]).touch(); signal.pause()"
            )
            try:
                with self.assertRaises(device.Cancelled):
                    device.run_tool([sys.executable, "-c", program, str(ready)],
                                    cancel=cancel, timeout=5)
            finally:
                timer.join(timeout=2)

    @staticmethod
    def wait_until_ready(ready, cancel):
        for _ in range(100):
            if ready.exists():
                cancel.set()
                break
            cancel.wait(0.02)
