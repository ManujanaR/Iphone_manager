"""Read local IPSW metadata without opening a restore session."""

from gettext import gettext as _
from pathlib import Path
import plistlib
import re
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZipFile

from . import device, parts


def inspect_ipsw(path, udid, cancel=None):
    device.check_cancelled(cancel)
    try:
        with ZipFile(path) as archive:
            manifests = [entry for entry in archive.infolist() if entry.filename == "BuildManifest.plist"]
            if len(manifests) != 1 or manifests[0].file_size > 8 * 1024 * 1024:
                raise ValueError
            manifest = plistlib.loads(archive.read(manifests[0]))
            if not isinstance(manifest, dict):
                raise ValueError
    except (OSError, BadZipFile, ValueError, ExpatError, RuntimeError) as error:
        raise device.DeviceError(_("Could not read a valid BuildManifest.plist from this IPSW.")) from error

    models = manifest.get("SupportedProductTypes")
    models = sorted({
        model for model in models if isinstance(model, str)
        and re.fullmatch(r"(?:iPhone|iPad|iPod)[0-9]+,[0-9]+", model)
    }) if isinstance(models, list) else []
    selected = (parts.read_payload("ideviceinfo", udid, "-x", "-k", "ProductType", cancel=cancel)
                if udid else None)
    device.check_cancelled(cancel)
    if not selected:
        compatibility = _("Select a connected device to check its model.")
    elif not models:
        compatibility = _("Supported models are unavailable in the manifest.")
    elif selected in models:
        compatibility = _("The manifest lists the selected device model.")
    else:
        compatibility = _("The manifest does not list the selected device model.")

    version = manifest.get("ProductVersion")
    build = manifest.get("ProductBuildVersion")
    lines = [
        (_("Firmware file"), Path(path).name),
        (_("Version"), version if isinstance(version, str) else _("Unavailable")),
        (_("Build"), build if isinstance(build, str) else _("Unavailable")),
        (_("Supported models"), ", ".join(models) or _("Unavailable")),
        (_("Model compatibility"), compatibility),
        (_("Apple signing status"), _("Not checked")),
    ]
    return "\n".join(f"{label}: {value}" for label, value in lines)
