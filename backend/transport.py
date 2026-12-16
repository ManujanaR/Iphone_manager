"""USB device selection and paired sessions using the system usbmuxd daemon."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import re


class BackendError(Exception):
    """A user-facing operation failure."""


@dataclass(frozen=True)
class Device:
    identifier: str


def device_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{8}-?[a-fA-F0-9]{16}", value):
        raise BackendError("Select a connected USB device.")
    return value


def usb_devices(devices):
    found = []
    for entry in devices:
        if entry.connection_type == "USB":
            try:
                found.append(Device(device_id(entry.serial)))
            except BackendError:
                continue
    return tuple(dict.fromkeys(found))


def driver():
    try:
        from pymobiledevice3 import usbmux
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.exceptions import PyMobileDevice3Exception
    except ImportError as exc:
        raise BackendError("Install the pinned pymobiledevice3 dependencies to use USB.") from exc
    return usbmux, create_using_usbmux, PyMobileDevice3Exception


async def list_devices():
    mux, _, driver_error = driver()
    try:
        async with asyncio.timeout(10):
            return usb_devices(await mux.list_devices())
    except (driver_error, OSError) as exc:
        raise BackendError("Cannot read the host usbmuxd device list.") from exc


async def watch_devices():
    mux, _, driver_error = driver()
    try:
        async with await mux.create_mux() as listener:
            await listener.listen()
            yield usb_devices(await mux.list_devices())
            while True:
                await listener.receive_device_state_update()
                yield usb_devices(await mux.list_devices())
    except (driver_error, OSError) as exc:
        raise BackendError("The host usbmuxd connection ended.") from exc


@asynccontextmanager
async def session(identifier, *, pair=False):
    identifier = device_id(identifier)
    _, connect, driver_error = driver()
    try:
        async with asyncio.timeout(65 if pair else 15):
            client = await connect(
                serial=identifier, connection_type="USB", autopair=pair,
                pair_timeout=60 if pair else None, label="Docklane",
            )
    except (driver_error, OSError) as exc:
        detail = str(exc).replace(identifier, "[device ID]")
        raise BackendError(
            f"USB session failed. Unlock the device and accept the trust prompt if shown. {detail}"
        ) from exc
    async with client:
        if not client.paired:
            raise BackendError("Select Pair, then accept the trust prompt on the unlocked device.")
        yield client


async def pair_device(identifier):
    async with session(identifier, pair=True):
        return "Trust established."
