"""USB workflows backed by the system's libimobiledevice tools."""

from gettext import gettext as _
import os
from pathlib import Path
import plistlib
import re
import shutil
import signal
import stat
import subprocess
import tarfile
import tempfile
import time
from xml.parsers.expat import ExpatError


class DeviceError(Exception):
    pass


class Cancelled(DeviceError):
    pass


def check_cancelled(cancel):
    if cancel and cancel.is_set():
        raise Cancelled(_("Operation cancelled."))


def run_tool(arguments, *, cancel=None, timeout=45):
    check_cancelled(cancel)
    try:
        process = subprocess.Popen(
            arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace",
            env={**os.environ, "LC_ALL": "C"},
        )
    except FileNotFoundError as error:
        raise DeviceError(_("Required tool is missing: %s") % arguments[0]) from error

    started = time.monotonic()
    while True:
        try:
            output, errors = process.communicate(timeout=0.2)
            check_cancelled(cancel)
            break
        except subprocess.TimeoutExpired:
            cancelled = cancel and cancel.is_set()
            expired = timeout is not None and time.monotonic() - started >= timeout
            if cancelled or expired:
                process.send_signal(signal.SIGINT)
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate()
                check_cancelled(cancel)
                raise DeviceError(_("%s timed out.") % arguments[0])

    if process.returncode:
        detail = errors.strip() or output.strip()
        raise DeviceError(detail or _("%s failed.") % arguments[0])
    return output.strip()


def valid_udid(value):
    return isinstance(value, str) and bool(
        re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{8}-[0-9a-fA-F]{16}", value)
    )


def connected_devices(cancel=None):
    return list(dict.fromkeys(
        line for line in run_tool(["idevice_id", "-l"], cancel=cancel).splitlines()
        if valid_udid(line)
    ))


def device_command(tool, udid, *arguments, cancel=None, timeout=45):
    if not valid_udid(udid):
        raise DeviceError(_("Select a connected USB device."))
    return run_tool([tool, "-u", udid, *arguments], cancel=cancel, timeout=timeout)


def pair(udid, cancel=None):
    device_command("idevicepair", udid, "pair", cancel=cancel, timeout=90)
    device_command("idevicepair", udid, "validate", cancel=cancel)
    return _("Device paired. Keep the device unlocked for the next operation.")


def device_info(udid, cancel=None):
    data = device_command("ideviceinfo", udid, "-x", cancel=cancel)
    try:
        fields = plistlib.loads(data.encode())
    except (ValueError, plistlib.InvalidFileException, ExpatError) as error:
        raise DeviceError(_("Could not read device information.")) from error
    if not isinstance(fields, dict):
        raise DeviceError(_("Could not read device information."))
    labels = {
        "DeviceName": _("Name"), "ProductType": _("Model identifier"),
        "ProductVersion": _("iOS version"), "BuildVersion": _("Build"),
        "HardwareModel": _("Hardware model"), "DeviceClass": _("Device class"),
    }
    return "\n".join(
        f"{label}: {fields.get(key) or _('Unavailable')}" for key, label in labels.items()
    )


def storage_info(udid, cancel=None):
    fields = {}
    for key, label in (
        ("TotalDiskCapacity", _("Device capacity")),
        ("TotalDataCapacity", _("Data volume capacity")),
        ("TotalDataAvailable", _("Available data space")),
    ):
        result = device_command("ideviceinfo", udid, "-q", "com.apple.disk_usage",
                                "-k", key, cancel=cancel)
        fields[label] = _("%.1f GiB") % (int(result) / 1024**3) if result.isdecimal() else _("Unavailable")
    return "\n".join(f"{label}: {info}" for label, info in fields.items())


def list_apps(udid, cancel=None):
    help_text = run_tool(["ideviceinstaller", "--help"], cancel=cancel)
    command = "-l" if "--list-apps" in help_text else "list"
    return device_command("ideviceinstaller", udid, command, cancel=cancel)


def diagnostics(udid, cancel=None):
    # libimobiledevice 1.4.0 can crash when the diagnostics type is omitted.
    return device_command("idevicediagnostics", udid, "diagnostics", "All", cancel=cancel)


def running_processes(udid, cancel=None):
    return device_command("idevicesyslog", udid, "pidlist", cancel=cancel)


def publish_directory(parent, label, operation, cancel):
    parent = Path(parent).resolve(strict=True)
    staging = Path(tempfile.mkdtemp(prefix=f"{label}-", suffix=".partial", dir=parent))
    complete = staging.with_suffix("")
    try:
        operation(staging)
        check_cancelled(cancel)
        if complete.exists() or complete.is_symlink():
            raise DeviceError(_("An output folder with the same name already exists."))
        staging.rename(complete)
    except (OSError, DeviceError) as error:
        raise DeviceError(
            _("%(error)s\nIncomplete output: %(path)s") % {"error": error, "path": staging}
        ) from error
    return _("Saved to %s") % complete


def backup(udid, parent, cancel=None):
    def create_backup(staging):
        device_command("idevicebackup2", udid, "backup", str(staging),
                       cancel=cancel, timeout=None)
        try:
            with (staging / udid / "Status.plist").open("rb") as status:
                finished = plistlib.load(status).get("SnapshotState") == "finished"
        except (OSError, AttributeError, ValueError, plistlib.InvalidFileException, ExpatError):
            finished = False
        if not finished:
            raise DeviceError(_("The backup tool did not produce a finished snapshot."))

    return publish_directory(parent, "backup", create_backup, cancel)


def screenshot(udid, parent, cancel=None):
    def capture(staging):
        device_command("idevicescreenshot", udid, str(staging / "screenshot"), cancel=cancel)
        for name, signature in (
            ("screenshot.png", b"\x89PNG\r\n\x1a\n"),
            ("screenshot.tiff", b"MM\0*"),
        ):
            image = staging / name
            if image.is_file():
                with image.open("rb") as stream:
                    if stream.read(len(signature)) == signature and stream.read(1):
                        return
        raise DeviceError(_("The device did not produce a supported screenshot."))

    return publish_directory(parent, "screenshot", capture, cancel)


def export_device_logs(udid, parent, cancel=None):
    def collect(staging):
        archive_path = staging / "device-logs.tar"
        start_time = int(time.time()) - 300
        device_command("idevicesyslog", udid, "--start-time", str(start_time),
                       "--size-limit", "8388608", "archive", str(archive_path),
                       cancel=cancel, timeout=90)
        if not archive_path.is_file() or archive_path.stat().st_size > 32 * 1024 * 1024:
            raise DeviceError(_("The device did not produce a supported log archive."))
        try:
            with tarfile.open(archive_path, mode="r:") as archive:
                files = sum(member.isfile() and member.size > 0 for member in archive)
        except tarfile.TarError as error:
            raise DeviceError(_("The device returned an invalid log archive.")) from error
        if not files:
            raise DeviceError(_("The device did not return any log files."))

    return publish_directory(parent, "device-logs", collect, cancel)


def copy_media(source, destination, cancel):
    def propagate_error(error):
        raise error

    for directory, subdirectories, files in os.walk(source, onerror=propagate_error):
        check_cancelled(cancel)
        folder = Path(directory)
        target = destination / folder.relative_to(source)
        target.mkdir(exist_ok=True)
        subdirectories[:] = [name for name in subdirectories if not (folder / name).is_symlink()]
        for name in files:
            check_cancelled(cancel)
            path = folder / name
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            with path.open("rb") as original, (target / name).open("xb") as copy:
                while chunk := original.read(1024 * 1024):
                    check_cancelled(cancel)
                    copy.write(chunk)


def export_media(udid, parent, photos_only, cancel=None):
    if not valid_udid(udid):
        raise DeviceError(_("Select a connected USB device."))
    unmount = shutil.which("fusermount3") or shutil.which("fusermount")
    if not unmount:
        raise DeviceError(_("Install the FUSE unmount tool to export media."))

    def export(staging):
        mount = Path(tempfile.mkdtemp(prefix="docklane-media-"))
        mounted = False
        try:
            check_cancelled(cancel)
            run_tool(["ifuse", "-u", udid, "-o", "ro", str(mount)])
            mounted = os.path.ismount(mount)
            if not mounted:
                raise DeviceError(_("The device media folder could not be mounted."))
            source = mount / "DCIM" if photos_only else mount
            if source.is_symlink() or not source.is_dir():
                raise DeviceError(_("The device did not expose a photo folder."))
            copy_media(source, staging, cancel)
        finally:
            try:
                if mounted or os.path.ismount(mount):
                    run_tool([unmount, "-u", str(mount)])
                mount.rmdir()
            except (OSError, DeviceError) as error:
                raise DeviceError(_("Could not release %(path)s: %(error)s") %
                                  {"path": mount, "error": error}) from error

    return publish_directory(parent, "photos" if photos_only else "media", export, cancel)
