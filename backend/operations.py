"""Operations through the corresponding public paired-device services."""

from datetime import datetime
from pathlib import Path
import plistlib
import re
import tempfile

from .files import require_lab
from .transport import BackendError, session


async def apps(identifier):
    from pymobiledevice3.services.installation_proxy import InstallationProxyService

    async with session(identifier) as client, InstallationProxyService(client) as proxy:
        records = await proxy.get_apps(application_type="User")
    return [
        {"id": bundle, "name": record.get("CFBundleDisplayName") or record.get("CFBundleName") or bundle,
         "version": record.get("CFBundleShortVersionString")}
        for bundle, record in sorted(records.items()) if isinstance(record, dict)
    ]


async def change_apps(identifier, *, ipa=None, remove=None, confirmed=False):
    require_lab(confirmed)
    from pymobiledevice3.services.installation_proxy import InstallationProxyService

    if (ipa is None) == (remove is None):
        raise BackendError("Choose one app operation.")
    if ipa is not None:
        ipa = Path(ipa).resolve(strict=True)
        if ipa.suffix.lower() != ".ipa" or not ipa.is_file():
            raise BackendError("Choose a local signed IPA file.")
    elif not isinstance(remove, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,254}", remove):
        raise BackendError("Choose a valid app identifier.")
    async with session(identifier) as client, InstallationProxyService(client) as proxy:
        if ipa:
            await proxy.install_from_local(ipa)
        else:
            await proxy.uninstall(remove)


async def logs(identifier):
    from pymobiledevice3.services.os_trace import OsTraceService

    async with session(identifier) as client, OsTraceService(client) as trace:
        async for record in trace.syslog():
            yield str(record.message)


async def power(identifier, action, *, confirmed=False):
    require_lab(confirmed)
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    async with session(identifier) as client:
        if action == "recovery":
            await client.enter_recovery()
        elif action == "reboot":
            async with DiagnosticsService(client) as diagnostics:
                await diagnostics.restart()
        else:
            raise BackendError("Unsupported power action.")


def staging_folder(parent, label):
    return Path(tempfile.mkdtemp(prefix=f"{label}-{datetime.now():%Y%m%d}-", suffix=".partial", dir=parent))


async def backup(identifier, parent):
    from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service

    folder = staging_folder(parent, "backup")
    async with session(identifier) as client, Mobilebackup2Service(client) as service:
        await service.backup(backup_directory=folder)
        status_file = folder / client.udid / "Status.plist"
    if not status_file.is_file():
        raise BackendError(f"No completed backup status found. Incomplete output: {folder}")
    with status_file.open("rb") as source:
        status = plistlib.load(source)
    if not isinstance(status, dict) or status.get("SnapshotState") != "finished":
        raise BackendError(f"The backup did not report completion. Incomplete output: {folder}")
    return folder.rename(folder.with_suffix(""))


async def restore_backup(identifier, directory, *, password="", confirmed=False):
    require_lab(confirmed)
    from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service

    directory = Path(directory).resolve(strict=True)
    async with session(identifier) as client, Mobilebackup2Service(client) as service:
        source = directory / identifier
        if source.resolve() != source or not source.is_dir():
            raise BackendError("Choose a completed local backup of the selected device.")
        with (source / "Status.plist").open("rb") as stream:
            status = plistlib.load(stream)
        if not isinstance(status, dict) or status.get("SnapshotState") != "finished":
            raise BackendError("The selected backup does not report completion.")
        await service.restore(backup_directory=directory, source=identifier,
                              password=password, system=False, remove=False)


async def screenshot(identifier, parent):
    from pymobiledevice3.services.screenshot import ScreenshotService

    async with session(identifier) as client, ScreenshotService(client) as service:
        data = await service.take_screenshot()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        suffix = "png"
    elif data.startswith((b"MM\0*", b"II*\0")):
        suffix = "tiff"
    else:
        raise BackendError("The screenshot service returned an unknown image format.")
    folder = staging_folder(parent, "screenshot")
    (folder / f"screen.{suffix}").write_bytes(data)
    return folder.rename(folder.with_suffix(""))


async def crash_reports(identifier, parent):
    from pymobiledevice3.services.crash_reports import CrashReportsManager

    folder = staging_folder(parent, "crashes")
    async with session(identifier) as client, CrashReportsManager(client) as service:
        await service.pull(str(folder), erase=False, progress_bar=False)
    if not any(path.is_file() for path in folder.rglob("*")):
        raise BackendError(f"No crash reports were downloaded. Incomplete output: {folder}")
    return folder.rename(folder.with_suffix(""))
