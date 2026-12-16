"""Read-only IPSW inspection and an advisory firmware catalog."""

import asyncio
import json
from pathlib import Path
import plistlib
import re
import sys
from urllib.request import Request, urlopen
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZipFile

from .files import require_lab
from .transport import BackendError, session


def inspect_ipsw(path):
    path = Path(path)
    try:
        with ZipFile(path) as archive:
            records = [entry for entry in archive.infolist() if entry.filename == "BuildManifest.plist"]
            if len(records) != 1 or records[0].file_size > 8 * 1024 * 1024:
                raise ValueError
            manifest = plistlib.loads(archive.read(records[0]))
        if not isinstance(manifest, dict):
            raise ValueError
    except (OSError, BadZipFile, ExpatError, ValueError, RuntimeError) as exc:
        raise BackendError("This IPSW does not contain a readable build manifest.") from exc
    supported = manifest.get("SupportedProductTypes")
    return {
        "file": path.name, "version": manifest.get("ProductVersion"),
        "build": manifest.get("ProductBuildVersion"),
        "models": [value for value in supported if device_model(value)] if isinstance(supported, list) else [],
        "signed": None,
    }


def device_model(value):
    return isinstance(value, str) and bool(re.fullmatch(r"(?:iPhone|iPad|iPod)[0-9]+,[0-9]+", value))


def _catalog(model):
    request = Request(f"https://api.ipsw.me/v4/device/{model}?type=ipsw",
                      headers={"User-Agent": "Docklane clean-room firmware catalog"})
    with urlopen(request, timeout=10) as response:
        payload = response.read(2_000_001)
    if len(payload) > 2_000_000:
        raise BackendError("The firmware catalog response exceeded the supported size.")
    try:
        data = json.loads(payload)
        rows = data["firmwares"]
        if data["identifier"] != model or not isinstance(rows, list):
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise BackendError("The firmware catalog returned an unexpected response.") from exc
    return [
        {"version": row.get("version"), "build": row.get("buildid"),
         "catalog_signed": row.get("signed"), "size": row.get("filesize")}
        for row in rows if isinstance(row, dict) and row.get("identifier") == model
    ]


async def catalog(model):
    if not device_model(model):
        raise BackendError("A valid device model is needed to look up firmware.")
    return await asyncio.to_thread(_catalog, model)


async def apply_signed_ipsw(identifier, path, *, confirmed=False, erase=False, confirm_erase=False):
    require_lab(confirmed)
    if erase and not confirm_erase:
        raise BackendError("Confirm erase separately before starting a firmware restore.")
    path = Path(path).resolve(strict=True)
    manifest = inspect_ipsw(path)
    async with session(identifier) as client:
        model = await client.get_value(key="ProductType")
        ecid = await client.get_value(key="UniqueChipID")
    if model not in manifest["models"] or type(ecid) is not int or ecid <= 0:
        raise BackendError("The selected device could not be matched to the IPSW and its ECID.")
    arguments = ["restore", "update", "--ecid", hex(ecid), "--ipsw", str(path)]
    if erase:
        arguments.append("--erase")
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "pymobiledevice3", *arguments,
        stdin=asyncio.subprocess.DEVNULL,
    )
    # An already-started restore owns the device until the upstream process exits.
    finished = asyncio.create_task(process.wait())
    try:
        status = await asyncio.shield(finished)
    except asyncio.CancelledError:
        await finished
        raise
    if status:
        raise BackendError(f"The signed firmware operation ended with status {status}.")
