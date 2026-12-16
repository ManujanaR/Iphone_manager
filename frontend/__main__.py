"""Native GTK workspace for the clean-room Docklane backend."""

import argparse
import asyncio
from concurrent.futures import CancelledError
import gettext
from gettext import gettext as _
import json
from pathlib import PurePosixPath
from threading import Thread

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

from backend import files, firmware, operations, transport, verification


class Window(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Docklane Next")
        self.set_default_size(1080, 680)
        self.loop = asyncio.new_event_loop()
        Thread(target=self.loop.run_forever, daemon=True).start()
        self.active = None
        self.worker_task = None
        self.cancel_requested = False
        self.watch = None
        self.last_report = None
        self.known_devices = ()
        self.connect("delete-event", self.close_window)

        bar = Gtk.HeaderBar(title="Docklane Next", show_close_button=True)
        self.set_titlebar(bar)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=14)
        self.add(root)
        controls = Gtk.Box(spacing=10)
        root.pack_start(controls, False, False, 0)
        self.selection = Gtk.ComboBoxText(hexpand=True)
        self.selection.get_accessible().set_name(_("USB device"))
        self.selection.connect("changed", self.select_device)
        controls.pack_start(self.selection, True, True, 0)
        self.button(controls, "Refresh", self.refresh)
        self.button(controls, "Pair", lambda: self.device_job(transport.pair_device))
        self.button(controls, "Cancel task", self.cancel)

        self.summary = Gtk.Label(label=_("Connect and unlock an iPhone or iPad."), xalign=0, wrap=True)
        root.pack_start(self.summary, False, False, 0)
        self.storage = Gtk.ProgressBar(show_text=True, text=_("Storage unavailable"))
        self.storage.get_accessible().set_name(_("Data volume usage"))
        root.pack_start(self.storage, False, False, 0)

        workspace = Gtk.Box(spacing=12)
        root.pack_start(workspace, True, True, 0)
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        sidebar = Gtk.StackSidebar(stack=self.pages, width_request=176)
        workspace.pack_start(sidebar, False, False, 0)
        workspace.pack_start(self.pages, True, True, 0)

        info = self.page("info", "Info & Verification")
        self.button(info, "Read verification report", lambda: self.device_job(verification.report, done=self.show_report))
        self.button(info, "Compare with saved reference", self.compare)
        self.button(info, "Save verification reference", self.save_reference)
        self.button(info, "Export report JSON", self.export_report)
        model = Gtk.ListStore(str, str, str, str, str)
        view = Gtk.TreeView(model=model)
        for index, label in enumerate((_("Check"), _("Current reading"), _("Saved reference"), _("Result"), _("Source"))):
            column = Gtk.TreeViewColumn(label, Gtk.CellRendererText(), text=index)
            column.set_resizable(True)
            view.append_column(column)
        self.rows = model
        info.pack_start(self.scroll(view), True, True, 0)

        apps = self.page("apps", "Apps")
        self.button(apps, "List installed apps", lambda: self.device_job(
            operations.apps, done=lambda records: self.render(self.app_output, records)))
        self.app_output = self.text_panel(apps)
        self.render(self.app_output, _("IPA installation and removal await validation on a separate device."))

        media = self.page("files", "Photos & Files")
        self.directory = "/DCIM"
        self.location = Gtk.Entry(text=self.directory)
        self.location.get_accessible().set_name(_("Media folder"))
        self.location.connect("activate", lambda _field: self.browse(self.location.get_text()))
        media.pack_start(self.location, False, False, 0)
        self.button(media, "Open folder", lambda: self.browse(self.location.get_text()))
        self.button(media, "Parent folder", lambda: self.browse(str(PurePosixPath(self.directory).parent)))
        self.button(media, "Export selected file", self.export_file)
        self.entries = Gtk.ListStore(str, str, bool, str)
        self.file_list = Gtk.TreeView(model=self.entries)
        for index, label in ((0, _("Name")), (3, _("Size or kind"))):
            self.file_list.append_column(Gtk.TreeViewColumn(label, Gtk.CellRendererText(), text=index))
        self.file_list.connect("row-activated", self.open_row)
        media.pack_start(self.scroll(self.file_list), True, True, 0)

        backup = self.page("backup", "Backup & Flash")
        self.button(backup, "Create local backup", lambda: self.export_to_folder(operations.backup))
        self.button(backup, "Inspect local IPSW", self.inspect_ipsw)
        self.button(backup, "Browse firmware catalog", self.browse_firmware)
        self.backup_output = self.text_panel(backup)
        self.render(self.backup_output, _("Firmware updates and restore await validation on a separate device."))

        tools = self.page("tools", "Toolbox")
        self.button(tools, "Stream device log", self.stream)
        self.button(tools, "Capture screenshot", lambda: self.export_to_folder(operations.screenshot))
        self.button(tools, "Export crash reports", lambda: self.export_to_folder(operations.crash_reports))
        self.tools_output = self.text_panel(tools)
        self.render(self.tools_output, _("Reboot and recovery await validation on a separate device."))

        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True)
        root.pack_start(self.status, False, False, 0)
        self.show_all()
        self.refresh()
        self.watch = asyncio.run_coroutine_threadsafe(self.watch_usb(), self.loop)

    def page(self, key, title):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, margin=8)
        self.pages.add_titled(box, key, _(title))
        return box

    @staticmethod
    def button(container, label, callback):
        button = Gtk.Button(label=_(label), halign=Gtk.Align.START)
        button.connect("clicked", lambda _button: callback())
        container.pack_start(button, False, False, 0)

    @staticmethod
    def scroll(child):
        region = Gtk.ScrolledWindow()
        region.add(child)
        return region

    def text_panel(self, parent):
        view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        parent.pack_start(self.scroll(view), True, True, 0)
        return view

    @staticmethod
    def render(view, value):
        view.get_buffer().set_text(value if isinstance(value, str) else json.dumps(value, indent=2, default=str))

    def submit(self, coroutine, done=None):
        if self.active is not None:
            coroutine.close()
            self.status.set_text(_("Wait for the current task or cancel it."))
            return
        self.status.set_text(_("Working…"))
        self.cancel_requested = False

        async def run():
            self.worker_task = asyncio.current_task()
            try:
                if self.cancel_requested:
                    coroutine.close()
                    raise asyncio.CancelledError
                return await coroutine
            finally:
                self.worker_task = None

        self.active = asyncio.run_coroutine_threadsafe(run(), self.loop)
        self.active.add_done_callback(lambda result: GLib.idle_add(self.finish, result, done))

    def finish(self, future, done):
        self.active = None
        if future.cancelled():
            self.status.set_text(_("Cancelled."))
            return GLib.SOURCE_REMOVE
        try:
            value = future.result()
        except CancelledError:
            self.status.set_text(_("Cancelled."))
        except Exception as error:
            self.status.set_text(str(error) or type(error).__name__)
        else:
            self.status.set_text(str(value) if isinstance(value, (str, PurePosixPath)) else _("Completed."))
            if done:
                done(value)
        return GLib.SOURCE_REMOVE

    def cancel(self):
        if self.active:
            self.cancel_requested = True
            self.status.set_text(_("Cancelling…"))

            def interrupt():
                if self.worker_task is not None:
                    self.worker_task.cancel()

            self.loop.call_soon_threadsafe(interrupt)

    def close_window(self, _window, _event):
        if self.active is not None:
            self.status.set_text(_("Cancel the active task or let it finish before closing."))
            return True

        async def shutdown():
            tasks = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.loop.call_soon(self.loop.stop)

        asyncio.run_coroutine_threadsafe(shutdown(), self.loop)
        return False

    def refresh(self):
        def update(devices):
            self.update_devices(devices)
            if self.selection.get_active_id() and self.last_report is None and self.active is None:
                self.device_job(verification.report, done=self.show_report)
        self.submit(transport.list_devices(), update)

    async def watch_usb(self):
        try:
            async for devices in transport.watch_devices():
                GLib.idle_add(self.update_devices, devices)
        except transport.BackendError:
            return

    def update_devices(self, devices):
        if devices != self.known_devices:
            previous = self.selection.get_active_id()
            self.known_devices = devices
            self.selection.remove_all()
            for entry in devices:
                self.selection.append(entry.identifier, _("USB device …%s") % entry.identifier[-8:])
            if previous in {entry.identifier for entry in devices}:
                self.selection.set_active_id(previous)
            elif len(devices) == 1:
                self.selection.set_active(0)
        return GLib.SOURCE_REMOVE

    def select_device(self, _combo):
        self.last_report = None
        self.rows.clear()
        self.entries.clear()
        self.directory = "/DCIM"
        self.location.set_text(self.directory)
        self.summary.set_text(_("USB device selected. Read its verification report.") if self.selection.get_active_id()
                              else _("Connect and unlock an iPhone or iPad."))
        self.storage.set_fraction(0)
        self.storage.set_text(_("Storage unavailable"))
        if self.selection.get_active_id() and self.active is None:
            self.device_job(verification.report, done=self.show_report)

    def device_job(self, action, *arguments, done=None):
        identifier = self.selection.get_active_id()
        if identifier is None:
            self.status.set_text(_("Select a connected USB device."))
            return
        def selected_done(value):
            if done and identifier == self.selection.get_active_id():
                done(value)
        self.submit(action(identifier, *arguments), selected_done)

    def show_report(self, result):
        self.last_report = result
        self.rows.clear()
        current = {}
        for row in result["rows"]:
            current[row["key"]] = row["value"]
            self.rows.append([
                row["label"], self.display(row["value"]), self.display(row["reference"]),
                row["result"].replace("_", " ").capitalize(), row["source"] or "—",
            ])
        charge = current.get("BatteryCurrentCapacity")
        battery = f"{charge}%" if charge is not None else "unavailable"
        self.summary.set_text(
            f"{current.get('DeviceName') or 'iPhone or iPad'}   ·   "
            f"{current.get('RegulatoryModelNumber') or current.get('ProductType') or 'Model unavailable'}   ·   "
            f"iOS {current.get('ProductVersion') or 'unavailable'}   ·   Battery {battery}"
        )
        capacity, free = current.get("TotalDataCapacity"), current.get("TotalDataAvailable")
        if type(capacity) is int and capacity > 0 and type(free) is int and 0 <= free <= capacity:
            self.storage.set_fraction((capacity - free) / capacity)
            self.storage.set_text(f"{free / 10**9:.1f} GB free of {capacity / 10**9:.1f} GB")
        else:
            self.storage.set_fraction(0)
            self.storage.set_text(_("Storage unavailable"))

    @staticmethod
    def display(value):
        if value is None:
            return "—"
        if type(value) is bool:
            return _("Yes") if value else _("No")
        return str(value)

    def choose(self, title, action, name=None):
        dialog = Gtk.FileChooserNative.new(_(title), self, action, _("Select"), _("Cancel"))
        if name:
            dialog.set_current_name(name)
        result = dialog.get_filename() if dialog.run() == Gtk.ResponseType.ACCEPT else None
        dialog.destroy()
        return result

    def compare(self):
        path = self.choose("Open saved reference", Gtk.FileChooserAction.OPEN)
        if path:
            self.device_job(verification.report, path, done=self.show_report)

    def save_document(self, title, handler, filename):
        if self.last_report is None:
            self.status.set_text(_("Read the verification report first."))
            return
        report = self.last_report
        path = self.choose(title, Gtk.FileChooserAction.SAVE, filename)
        if path:
            self.submit(asyncio.to_thread(handler, path, report))

    def save_reference(self):
        self.save_document("Save reference", verification.save_reference, "verification-reference.json")

    def export_report(self):
        self.save_document("Export verification JSON", verification.save_json, "verification-report.json")

    def browse(self, path):
        def on_result(entries):
            self.directory = str(files.media_path(path))
            self.location.set_text(self.directory)
            self.entries.clear()
            for item in entries:
                self.entries.append([
                    item["name"], item["path"], item["directory"],
                    _("Folder") if item["directory"] else self.display(item["size"]),
                ])
        self.device_job(files.browse, path, done=on_result)

    def open_row(self, _tree, row, _column):
        if self.entries[row][2]:
            self.browse(self.entries[row][1])

    def export_file(self):
        model, iterator = self.file_list.get_selection().get_selected()
        if iterator is None or model[iterator][2]:
            self.status.set_text(_("Select a file to export."))
            return
        name, source = model[iterator][0:2]
        path = self.choose("Export selected file", Gtk.FileChooserAction.SAVE, name)
        if path:
            self.device_job(files.download, source, path)

    def export_to_folder(self, action):
        path = self.choose("Choose destination folder", Gtk.FileChooserAction.SELECT_FOLDER)
        if path:
            self.device_job(action, path)

    def inspect_ipsw(self):
        path = self.choose("Open local IPSW", Gtk.FileChooserAction.OPEN)
        if path:
            self.submit(asyncio.to_thread(firmware.inspect_ipsw, path),
                        lambda result: self.render(self.backup_output, result))

    def browse_firmware(self):
        fields = self.last_report["rows"] if self.last_report else []
        model = next((row["value"] for row in fields if row["key"] == "ProductType"), None)
        if model is None:
            self.status.set_text(_("Read the verification report to identify the device model."))
            return
        self.submit(firmware.catalog(model), lambda result: self.render(self.backup_output, result))

    def stream(self):
        self.render(self.tools_output, "")
        async def read(identifier):
            async for message in operations.logs(identifier):
                GLib.idle_add(self.append_log, identifier, message)
        self.device_job(read)

    def append_log(self, identifier, message):
        if identifier == self.selection.get_active_id():
            buffer = self.tools_output.get_buffer()
            buffer.insert(buffer.get_end_iter(), message[:4096] + "\n")
            if buffer.get_line_count() > 1000:
                buffer.delete(buffer.get_start_iter(), buffer.get_iter_at_line(1))
        return GLib.SOURCE_REMOVE


def main():
    gettext.bindtextdomain("docklane-next", "/usr/share/locale")
    gettext.textdomain("docklane-next")
    parser = argparse.ArgumentParser(prog="docklane-next")
    parser.add_argument("--check", action="store_true", help="Check the installed GTK version")
    if parser.parse_args().check:
        print(f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}")
        return 0
    app = Gtk.Application(application_id="io.docklane.Next", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    app.connect("activate", lambda application: (application.get_active_window() or Window(application)).present())
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
