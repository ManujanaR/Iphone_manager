"""Open the installed clean-room workspace under a display with a fake iPhone."""

import asyncio
import time
from unittest.mock import patch

from backend import transport, verification
from frontend.__main__ import Gio, GLib, Gtk, Window


IDENTIFIER = "00008110-000000000000000A"
devices = (transport.Device(IDENTIFIER),)
sample = verification.make_report(
    IDENTIFIER,
    {"DeviceName": "Fixture iPhone", "ProductVersion": "26.2", "BatteryCurrentCapacity": 45,
     "RegulatoryModelNumber": "A2638", "TotalDataCapacity": 1000, "TotalDataAvailable": 400},
    {"DeviceName": "Lockdown"},
)


async def discover():
    return devices


async def watch():
    yield devices
    await asyncio.Future()


async def read_report(identifier):
    assert identifier == IDENTIFIER
    return sample


assert Gtk.init_check()[0], "A graphical test display is required"
app = Gtk.Application(application_id="io.docklane.Next.Test", flags=Gio.ApplicationFlags.NON_UNIQUE)
assert app.register()
with (
    patch.object(transport, "list_devices", discover),
    patch.object(transport, "watch_devices", watch),
    patch.object(verification, "report", read_report),
):
    window = Window(app)
    deadline = time.monotonic() + 5
    while (window.active is not None or window.last_report is None) and time.monotonic() < deadline:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    try:
        assert window.last_report == sample
        assert len(window.pages.get_children()) == 5
        assert "A2638" in window.summary.get_text()
        assert "45%" in window.summary.get_text()
        assert window.storage.get_fraction() == 0.6
        assert len(window.rows) == len(sample["rows"])
    finally:
        window.cancel()
        finish = time.monotonic() + 2
        while window.active is not None and time.monotonic() < finish:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)
        window.close_window(None, None)
        window.destroy()
