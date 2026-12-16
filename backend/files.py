"""Transfers in the normal paired AFC media namespace."""

from contextlib import suppress
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .transport import BackendError, session


def media_path(value):
    if not value.startswith("/") or "\x00" in value or "\\" in value:
        raise BackendError("Use an absolute AFC media path.")
    if any(part in {".", ".."} for part in value.split("/")):
        raise BackendError("Relative path segments are forbidden.")
    return PurePosixPath("/" + value.lstrip("/"))


async def check_path(afc, path, kind):
    for parent in reversed(path.parents):
        if parent != PurePosixPath("/") and (await afc.stat(str(parent))).get("st_ifmt") != "S_IFDIR":
            raise BackendError("An AFC path component is a link or is not a directory.")
    info = await afc.stat(str(path))
    if info.get("st_ifmt") != kind:
        raise BackendError("AFC path is a link or has an unexpected file type.")
    return info


async def browse(identifier, directory="/DCIM"):
    from pymobiledevice3.services.afc import AfcService

    path = media_path(directory)
    async with session(identifier) as client, AfcService(client) as afc:
        await check_path(afc, path, "S_IFDIR")
        entries = []
        for name in sorted(await afc.listdir(str(path))):
            if not name or "/" in name or "\\" in name or "\x00" in name or name in {".", ".."}:
                continue
            info = await afc.stat(str(path / name))
            if info.get("st_ifmt") in {"S_IFDIR", "S_IFREG"}:
                entries.append({"name": name, "path": str(path / name),
                                "directory": info["st_ifmt"] == "S_IFDIR",
                                "size": info.get("st_size")})
        return entries


async def download(identifier, source, destination):
    from pymobiledevice3.services.afc import AfcService

    path, destination = media_path(source), Path(destination)
    async with session(identifier) as client, AfcService(client) as afc:
        info = await check_path(afc, path, "S_IFREG")
        size = int(info["st_size"])
        handle = await afc.fopen(str(path), "r")
        staged = None
        try:
            with NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                staged = Path(output.name)
                remaining = size
                while remaining:
                    data = await afc.fread(handle, min(remaining, 1024 * 1024))
                    if not data or len(data) > remaining:
                        raise BackendError("The device returned an incomplete file.")
                    output.write(data)
                    remaining -= len(data)
        except BaseException:
            if staged:
                staged.unlink(missing_ok=True)
            raise
        finally:
            try:
                await afc.fclose(handle)
            except BaseException:
                if staged:
                    staged.unlink(missing_ok=True)
                raise
        try:
            destination.hardlink_to(staged)
        finally:
            staged.unlink(missing_ok=True)


def require_lab(confirmed):
    if not confirmed:
        raise BackendError("This device-changing operation is disabled until validated on a separate test device.")


async def upload(identifier, source, destination, *, confirmed=False):
    require_lab(confirmed)
    from pymobiledevice3.services.afc import AfcService
    from pymobiledevice3.exceptions import AfcFileNotFoundError, AfcException

    path = media_path(destination)
    source = Path(source).resolve(strict=True)
    if path == PurePosixPath("/") or not source.is_file():
        raise BackendError("Choose a file and an AFC destination filename.")
    staged = path.with_name(f".docklane-{uuid4().hex}.partial")
    async with session(identifier) as client, AfcService(client) as afc:
        await check_path(afc, path.parent, "S_IFDIR")
        try:
            await afc.stat(str(path))
        except AfcFileNotFoundError:
            pass
        else:
            raise BackendError("An AFC file with that name already exists.")
        try:
            await afc.push(str(source), str(staged), progress_bar=False)
            try:
                await afc.stat(str(path))
            except AfcFileNotFoundError:
                pass
            else:
                raise BackendError("An AFC file with that name already exists.")
            await afc.rename(str(staged), str(path))
        finally:
            with suppress(AfcException, OSError):
                await afc.rm_single(str(staged), force=True)


async def delete_file(identifier, value, *, confirmed=False):
    require_lab(confirmed)
    from pymobiledevice3.services.afc import AfcService

    path = media_path(value)
    async with session(identifier) as client, AfcService(client) as afc:
        await check_path(afc, path, "S_IFREG")
        await afc.rm_single(str(path))
