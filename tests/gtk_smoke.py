"""Exercise installed GTK under a virtual display without a connected phone."""

import time
from unittest.mock import patch

from docklane import dashboard, device
from docklane.__main__ import Gio, GLib, Gtk, Window
from docklane.parts import VerificationReport


application = Gtk.Application(application_id="io.docklane.SmokeTest", flags=Gio.ApplicationFlags.NON_UNIQUE)
if not application.register():
    raise RuntimeError("GTK application registration failed.")

data = dashboard.Dashboard(
    "Fixture phone", [("Model number", "A2638")],
    [("Charge level", "42%"), ("Maximum capacity", "87%")],
    [("Device capacity", "256 GB")], 0.42, 0.8, [],
    product_type="iPhone14,2",
)
report = VerificationReport([("Model number", "A2638", "A2638", "Unchanged")], [], "Test")
selected = "00008110-000012345678901A"
with (
    patch.object(device, "connected_devices", return_value=[selected]),
    patch.object(dashboard, "overview", return_value=data) as overview,
):
    window = Window(application)
    deadline = time.monotonic() + 5
    while window.cancel is not None and time.monotonic() < deadline:
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)
    assert window.cancel is None
    assert window.devices.get_active_id() == selected
    overview.assert_called_once()
    assert len(window.overview_actions) >= 3
    assert len(window.pages.get_children()) == 4

    def close_dialog():
        dialog, = [item for item in Gtk.Window.list_toplevels()
                   if isinstance(item, Gtk.Dialog) and item.get_visible()]
        dialog.response(Gtk.ResponseType.CLOSE)
        return GLib.SOURCE_REMOVE

    GLib.idle_add(close_dialog)
    window.show_battery_details(data)
    GLib.idle_add(close_dialog)
    window.present_verification_report(report)
    window.destroy()
