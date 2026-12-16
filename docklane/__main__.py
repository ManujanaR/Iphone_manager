import argparse
from gettext import gettext as _
import gettext
from pathlib import Path
import threading

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk

from . import device, parts


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Docklane")
        self.set_default_size(760, 520)
        self.connect("delete-event", self.on_close)

        header = Gtk.HeaderBar(title="Docklane", subtitle=_("iPhone and iPad"))
        header.set_show_close_button(True)
        self.set_titlebar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=18)
        self.add(content)
        connection = Gtk.Box(spacing=8)
        content.pack_start(connection, False, False, 0)
        device_label = Gtk.Label.new_with_mnemonic(_("_USB device"))
        connection.pack_start(device_label, False, False, 0)
        self.devices = Gtk.ComboBoxText(hexpand=True)
        device_label.set_mnemonic_widget(self.devices)
        self.devices.connect("changed", lambda *_: self.update_controls())
        connection.pack_start(self.devices, True, True, 0)
        self.refresh = Gtk.Button.new_with_mnemonic(_("_Refresh"))
        self.refresh.connect("clicked", self.refresh_devices)
        connection.pack_start(self.refresh, False, False, 0)

        actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8,
                              row_spacing=8, min_children_per_line=2, max_children_per_line=4,
                              homogeneous=True)
        content.pack_start(actions, False, False, 0)
        self.actions = []
        for label, handler in (
            (_("Pair"), device.pair),
            (_("Device information"), device.device_info),
            (_("Storage information"), device.storage_info),
            (_("Installed apps"), device.list_apps),
            (_("Diagnostics"), device.diagnostics),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, fn=handler, title=label:
                           self.start(title, fn, self.devices.get_active_id()))
            self.actions.append(button)
            actions.add(button)
        for label, handler, options in (
            (_("Export photos"), device.export_media, (True,)),
            (_("Export media files"), device.export_media, (False,)),
            (_("Create local backup"), device.backup, ()),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, fn=handler, args=options, title=label:
                           self.choose_folder(title, fn, args))
            self.actions.append(button)
            actions.add(button)
        for label, handler in (
            (_("Verification report"), self.show_parts_report),
            (_("Save verification reference"), self.save_parts_reference),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", handler)
            self.actions.append(button)
            actions.add(button)

        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        self.output = Gtk.TextView(editable=False, cursor_visible=False,
                                   wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                   left_margin=12, right_margin=12, top_margin=12)
        self.output.get_accessible().set_name(_("Operation details"))
        scroll.add(self.output)
        content.pack_start(scroll, True, True, 0)
        footer = Gtk.Box(spacing=8)
        content.pack_start(footer, False, False, 0)
        self.spinner = Gtk.Spinner()
        footer.pack_start(self.spinner, False, False, 0)
        self.status = Gtk.Label(xalign=0, wrap=True, hexpand=True)
        footer.pack_start(self.status, True, True, 0)
        self.cancel_button = Gtk.Button(label=_("Cancel"))
        self.cancel_button.connect("clicked", self.cancel_operation)
        footer.pack_end(self.cancel_button, False, False, 0)

        self.cancel = None
        self.show_all()
        self.refresh_devices()

    def update_controls(self):
        busy = self.cancel is not None
        selected = self.devices.get_active_id() is not None
        self.refresh.set_sensitive(not busy)
        self.devices.set_sensitive(not busy)
        self.cancel_button.set_sensitive(busy)
        for button in self.actions:
            button.set_sensitive(selected and not busy)

    def choose_folder(self, label, handler, options):
        selected = self.devices.get_active_id()
        dialog = Gtk.FileChooserDialog(title=label, transient_for=self,
                                       action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Select folder"), Gtk.ResponseType.OK)
        chosen = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if chosen:
            self.start(label, handler, selected, chosen, *options)

    def refresh_devices(self, *_signal_args):
        self.start(_("Looking for USB devices"), device.connected_devices,
                   on_success=self.show_devices)

    def show_parts_report(self, _button):
        selected = self.devices.get_active_id()
        self.start(_("Reading verification report"), parts.report, selected,
                   on_success=self.present_verification_report)

    def compare_parts_reference(self):
        selected = self.devices.get_active_id()
        dialog = Gtk.FileChooserDialog(title=_("Choose a saved verification reference"),
                                       transient_for=self, action=Gtk.FileChooserAction.OPEN)
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("Compare with reference"), Gtk.ResponseType.OK)
        path = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if path:
            self.start(_("Comparing verification report"), parts.report, selected, path,
                       on_success=self.present_verification_report)

    def present_verification_report(self, report):
        dialog = Gtk.Dialog(title=_("Device verification"), transient_for=self, modal=True)
        dialog.set_default_size(900, 600)
        save_html, compare = 1, 2
        dialog.add_button(_("Compare reference…"), compare)
        dialog.add_button(_("Save HTML report…"), save_html)
        dialog.add_button(_("_Close"), Gtk.ResponseType.CLOSE)
        dialog.set_default_response(Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(16)
        content.set_spacing(10)
        timestamp = Gtk.Label(label=report.captured_at, xalign=0)
        content.pack_start(timestamp, False, False, 0)
        model = Gtk.ListStore(str, str, str, str)
        for row in report.rows:
            model.append(row)
        table = Gtk.TreeView(model=model)
        table.set_grid_lines(Gtk.TreeViewGridLines.HORIZONTAL)
        table.get_accessible().set_name(_("Device verification readings"))
        for index, title in enumerate(parts.report_columns()):
            column = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=index)
            column.set_resizable(True)
            column.set_expand(True)
            table.append_column(column)
        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        scroll.add(table)
        content.pack_start(scroll, True, True, 0)
        notes = Gtk.Label(label="\n".join(report.notes), xalign=0, wrap=True, selectable=True)
        notes.set_max_width_chars(88)
        content.pack_start(notes, False, False, 0)
        dialog.show_all()
        self.status.set_text(_("Verification report ready."))
        response = dialog.run()
        dialog.destroy()
        if response == compare:
            self.compare_parts_reference()
        elif response == save_html:
            self.save_verification_report(report)

    def save_verification_report(self, report):
        title = _("Save verification report")
        dialog = Gtk.FileChooserDialog(title=title, transient_for=self,
                                       action=Gtk.FileChooserAction.SAVE)
        dialog.set_current_name("docklane-verification.html")
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Save"), Gtk.ResponseType.OK)
        path = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if path:
            self.start(title, parts.save_report, report, path)

    def save_parts_reference(self, _button):
        selected = self.devices.get_active_id()
        title = _("Save verification reference")
        dialog = Gtk.FileChooserDialog(title=title, transient_for=self,
                                       action=Gtk.FileChooserAction.SAVE)
        dialog.set_current_name("docklane-parts-reference.json")
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Save"), Gtk.ResponseType.OK)
        path = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if path:
            self.start(title, parts.save_reference, selected, path)

    def show_devices(self, devices):
        selected = self.devices.get_active_id()
        self.devices.remove_all()
        for udid in devices:
            label = _("Device ending in %s") % udid[-8:]
            self.devices.append(udid, label)
        if len(devices) == 1:
            self.devices.set_active(0)
        elif selected in devices:
            self.devices.set_active_id(selected)
        self.output.get_buffer().set_text(
            _("Unlock and connect your iPhone or iPad using a USB cable.")
            if not devices else _("Select a device and an action.")
        )
        self.status.set_text(_("USB devices found: %d") % len(devices))

    def start(self, label, handler, *arguments, on_success=None):
        if self.cancel is not None:
            return
        cancel = threading.Event()
        self.cancel = cancel
        self.spinner.start()
        self.status.set_text(label)
        self.output.get_buffer().set_text("")
        self.update_controls()

        def work():
            try:
                result = handler(*arguments, cancel=cancel)
            except (device.DeviceError, OSError) as error:
                GLib.idle_add(self.finish, None, str(error), on_success)
            else:
                GLib.idle_add(self.finish, result, None, on_success)

        threading.Thread(target=work, daemon=True).start()

    def finish(self, result, error, on_success):
        self.cancel = None
        self.spinner.stop()
        if error is not None:
            if on_success == self.show_devices:
                self.devices.remove_all()
            self.output.get_buffer().set_text(error)
            self.status.set_text(_("Operation did not complete."))
        elif on_success:
            on_success(result)
        else:
            self.output.get_buffer().set_text(result)
            self.status.set_text(_("Completed."))
        self.update_controls()
        return GLib.SOURCE_REMOVE

    def cancel_operation(self, *_signal_args):
        if self.cancel is not None:
            self.cancel.set()
            self.cancel_button.set_sensitive(False)
            self.status.set_text(_("Cancelling…"))

    def on_close(self, *_signal_args):
        if self.cancel is None:
            return False
        self.status.set_text(_("Wait for the operation to finish, or choose Cancel."))
        return True


def main():
    gettext.bindtextdomain("docklane", "/usr/share/locale")
    gettext.textdomain("docklane")
    parser = argparse.ArgumentParser(prog="docklane")
    parser.add_argument("--check", action="store_true", help=_("Check GTK availability"))
    if parser.parse_args().check:
        print(f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}")
        return 0
    app = Gtk.Application(application_id="io.docklane.Manager",
                          flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
    app.connect("activate", lambda application:
                (application.get_active_window() or Window(application)).present())
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
