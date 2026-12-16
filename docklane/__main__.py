import argparse
from gettext import gettext as _
import gettext
from pathlib import Path
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk
from PIL import Image

from . import dashboard, device, firmware, media, parts, photos


class Window(Gtk.ApplicationWindow):
    def __init__(self, application):
        super().__init__(application=application, title="Docklane")
        self.set_default_size(1050, 700)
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
        self.devices.connect("changed", self.on_device_selected)
        connection.pack_start(self.devices, True, True, 0)
        self.refresh = Gtk.Button.new_with_mnemonic(_("_Refresh"))
        self.refresh.connect("clicked", self.refresh_devices)
        connection.pack_start(self.refresh, False, False, 0)

        workspace = Gtk.Box(spacing=14)
        content.pack_start(workspace, True, True, 0)
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        navigation = Gtk.StackSidebar(stack=self.pages, width_request=152)
        navigation.get_style_context().add_class("dock-navigation")
        workspace.pack_start(navigation, False, False, 0)
        workspace.pack_start(self.pages, True, True, 0)
        overview_scroll = Gtk.ScrolledWindow()
        self.overview = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=14, spacing=12)
        overview_scroll.add(self.overview)
        self.pages.add_titled(overview_scroll, "overview", _("Overview"))

        tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=14, spacing=14)
        tools_scroll = Gtk.ScrolledWindow()
        tools_scroll.add(tools)
        self.pages.add_titled(tools_scroll, "toolbox", _("Toolbox"))
        self.actions = []
        self.overview_actions = []
        self.offline_actions = []
        connection_tools = self.tool_group(tools, _("Device and diagnostics"))
        for label, handler in (
            (_("Pair"), device.pair),
            (_("Device information"), device.device_info),
            (_("Storage information"), device.storage_info),
            (_("Installed apps"), device.list_apps),
            (_("Diagnostics"), device.diagnostics),
            (_("Running processes"), device.running_processes),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, fn=handler, title=label:
                           self.start(title, fn, self.devices.get_active_id()))
            self.add_tool(connection_tools, button)
        data_tools = self.tool_group(tools, _("Files and backup"))
        for label, handler, options in (
            (_("Export photos"), device.export_media, (True,)),
            (_("Export media files"), device.export_media, (False,)),
            (_("Create local backup"), device.backup, ()),
            (_("Capture screenshot"), device.screenshot, ()),
            (_("Export recent device logs"), device.export_device_logs, ()),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, fn=handler, args=options, title=label:
                           self.choose_folder(title, fn, args))
            self.add_tool(data_tools, button)
        ringtone = Gtk.Button(label=_("Make ringtone"))
        ringtone.connect("clicked", self.make_ringtone)
        data_tools.add(ringtone)
        self.offline_actions.append(ringtone)
        report_tools = self.tool_group(tools, _("Verification"))
        for label, handler in (
            (_("Verification report"), self.show_parts_report),
            (_("Save verification reference"), self.save_parts_reference),
        ):
            button = Gtk.Button(label=label)
            button.connect("clicked", handler)
            self.add_tool(report_tools, button)

        firmware_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=14)
        self.pages.add_titled(firmware_page, "firmware", _("Firmware"))
        firmware_page.pack_start(
            Gtk.Label(label=_("Inspect a local IPSW and check whether its manifest lists the connected device."),
                      xalign=0, wrap=True), False, False, 0,
        )
        firmware_import = Gtk.Button(label=_("Open IPSW…"), halign=Gtk.Align.START)
        firmware_import.connect("clicked", self.open_firmware)
        firmware_page.pack_start(firmware_import, False, False, 0)
        self.offline_actions.append(firmware_import)

        scroll = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        self.output = Gtk.TextView(editable=False, cursor_visible=False,
                                   wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                   left_margin=12, right_margin=12, top_margin=12)
        self.output.get_accessible().set_name(_("Operation details"))
        scroll.add(self.output)
        self.pages.add_titled(scroll, "activity", _("Activity"))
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
        self.populating_devices = False
        self.reset_overview(_("Unlock and connect your iPhone or iPad using a USB cable."))
        self.show_all()
        self.refresh_devices()

    @staticmethod
    def tool_group(container, title):
        group = Gtk.Frame(label=title)
        container.pack_start(group, False, False, 0)
        actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8,
                              row_spacing=8, min_children_per_line=1, max_children_per_line=3,
                              homogeneous=True, margin=8)
        group.add(actions)
        return actions

    def add_tool(self, group, button):
        self.actions.append(button)
        group.add(button)

    def reset_overview(self, message=None):
        self.overview_actions.clear()
        for child in self.overview.get_children():
            self.overview.remove(child)
        if message:
            self.overview.pack_start(Gtk.Label(label=message, xalign=0, wrap=True), False, False, 0)
            self.overview.show_all()

    def on_device_selected(self, _combo):
        self.update_controls()
        if not self.populating_devices:
            self.load_overview()

    def load_overview(self):
        selected = self.devices.get_active_id()
        self.pages.set_visible_child_name("overview")
        if selected is None:
            self.reset_overview(_("Select a connected USB device."))
            return
        self.reset_overview(_("Reading device information…"))
        self.start(_("Reading device information"), dashboard.overview, selected,
                   on_success=self.present_overview)

    @staticmethod
    def reading_card(title, rows, meter=None):
        frame = Gtk.Frame(label=title)
        grid = Gtk.Grid(column_spacing=18, row_spacing=7, margin=10)
        frame.add(grid)
        for index, (name, value) in enumerate(rows):
            grid.attach(Gtk.Label(label=name, xalign=0, wrap=True, hexpand=True), 0, index, 1, 1)
            grid.attach(Gtk.Label(label=value, xalign=1, selectable=True, wrap=True), 1, index, 1, 1)
        if meter is not None:
            progress = Gtk.ProgressBar(fraction=meter, hexpand=True)
            progress.get_accessible().set_name(title)
            grid.attach(progress, 0, len(rows), 2, 1)
        return frame

    def present_overview(self, details):
        self.reset_overview()
        hero = Gtk.Box(spacing=18)
        self.overview.pack_start(hero, False, False, 0)
        hero.pack_start(self.model_photo_card(details.product_type), False, False, 0)
        summary = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hero.pack_start(summary, True, True, 0)
        name = Gtk.Label(label=details.title, xalign=0, selectable=True, wrap=True)
        name.get_style_context().add_class("device-title")
        summary.pack_start(name, False, False, 0)
        summary.pack_start(self.reading_card(_("Device"), details.device), False, False, 0)
        controls = Gtk.Box(spacing=8)
        summary.pack_start(controls, False, False, 0)
        battery = Gtk.Button(label=_("Battery details"))
        battery.connect("clicked", lambda _button: self.show_battery_details(details))
        report = Gtk.Button(label=_("Verification report"))
        report.get_style_context().add_class("suggested-action")
        report.connect("clicked", self.show_parts_report)
        for button in (battery, report):
            controls.pack_start(button, False, False, 0)
            self.overview_actions.append(button)
        metrics = Gtk.FlowBox(homogeneous=True, selection_mode=Gtk.SelectionMode.NONE,
                              min_children_per_line=1, max_children_per_line=2, column_spacing=12, row_spacing=8)
        metrics.add(self.reading_card(_("Battery"), details.battery[:4], details.charge))
        metrics.add(self.reading_card(_("Storage"), details.storage, details.storage_used))
        self.overview.pack_start(metrics, False, False, 0)
        self.overview.show_all()
        self.status.set_text(_("Device overview ready."))

    def model_photo_card(self, product_type):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, width_request=230, margin=2)
        card.get_style_context().add_class("device-photo")
        photo = Gtk.Image.new_from_icon_name("phone-symbolic", Gtk.IconSize.DIALOG)
        photo.set_pixel_size(112)
        photo.set_size_request(-1, 200)
        photo.get_accessible().set_name(_("Device model photo"))
        card.pack_start(photo, True, True, 0)
        example = photos.MODEL_PHOTOS.get(product_type)
        caption = Gtk.Label(label=example.model if example else (product_type or _("USB device")),
                            wrap=True)
        caption.get_style_context().add_class("photo-caption")
        card.pack_start(caption, False, False, 0)
        credit = Gtk.LinkButton(label=_("Photo credit"), uri="https://commons.wikimedia.org/")
        credit.set_no_show_all(True)
        card.pack_start(credit, False, False, 0)
        download = None

        def display_photo(result):
            path, source = result
            if path is None:
                return
            try:
                with Image.open(path, formats=["PNG"]) as image:
                    if max(image.size) > 500:
                        raise ValueError
                    image.thumbnail((210, 235))
                    pixels = image.convert("RGB")
                    preview = GdkPixbuf.Pixbuf.new_from_bytes(
                        GLib.Bytes.new(pixels.tobytes()), GdkPixbuf.Colorspace.RGB, False,
                        8, pixels.width, pixels.height, pixels.width * 3,
                    )
            except (OSError, ValueError, GLib.Error, Image.DecompressionBombError):
                self.status.set_text(_("Could not display the saved model photo."))
                return
            photo.set_from_pixbuf(preview)
            if download is not None:
                download.hide()
            if source:
                credit.set_uri(source.source)
                credit.set_label(_("%(author)s · %(license)s") %
                                 {"author": source.author, "license": source.license})
                credit.show()
            else:
                credit.hide()
            self.status.set_text(_("Model photo ready."))

        path, source = photos.cached_photo(product_type)
        display_photo((path, source))
        if example and path is None:
            download = Gtk.Button(label=_("Load model photo"))
            download.connect("clicked", lambda _button: self.start(
                _("Loading model photo"), photos.download_model_photo, product_type,
                on_success=display_photo,
            ))
            card.pack_start(download, False, False, 0)
            self.overview_actions.append(download)
        if product_type:
            local = Gtk.Button(label=_("Choose local photo…"))
            local.connect("clicked", lambda _button: self.choose_local_photo(product_type, display_photo))
            card.pack_start(local, False, False, 0)
            self.overview_actions.append(local)
        return card

    def choose_local_photo(self, product_type, on_success):
        title = _("Choose local model photo")
        dialog = Gtk.FileChooserDialog(title=title, transient_for=self, action=Gtk.FileChooserAction.OPEN)
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Open"), Gtk.ResponseType.OK)
        images = Gtk.FileFilter()
        images.set_name(_("JPEG and PNG images"))
        images.add_mime_type("image/jpeg")
        images.add_mime_type("image/png")
        dialog.add_filter(images)
        path = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if path:
            self.start(title, photos.save_local_photo, product_type, path, on_success=on_success)

    def show_battery_details(self, details):
        dialog = Gtk.Dialog(title=_("Battery details"), transient_for=self, modal=True)
        dialog.add_button(_("_Close"), Gtk.ResponseType.CLOSE)
        dialog.set_default_size(460, -1)
        content = dialog.get_content_area()
        content.set_border_width(14)
        content.set_spacing(10)
        content.pack_start(self.reading_card(_("Battery readings"), details.battery, details.charge),
                           False, False, 0)
        if details.battery_notes:
            content.pack_start(Gtk.Label(label="\n".join(details.battery_notes), xalign=0, wrap=True),
                               False, False, 0)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def update_controls(self):
        busy = self.cancel is not None
        selected = self.devices.get_active_id() is not None
        self.refresh.set_sensitive(not busy)
        self.devices.set_sensitive(not busy)
        for button in self.offline_actions:
            button.set_sensitive(not busy)
        self.cancel_button.set_sensitive(busy)
        for button in self.actions + self.overview_actions:
            button.set_sensitive(selected and not busy)

    def choose_folder(self, label, handler, options):
        selected = self.devices.get_active_id()
        chosen = self.select_folder(label)
        if chosen:
            self.start(label, handler, selected, chosen, *options)

    def select_folder(self, label):
        dialog = Gtk.FileChooserDialog(title=label, transient_for=self,
                                       action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Select folder"), Gtk.ResponseType.OK)
        chosen = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        return chosen

    def make_ringtone(self, _button):
        title = _("Make ringtone")
        dialog = Gtk.FileChooserDialog(title=_("Choose an audio file"), transient_for=self,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Open"), Gtk.ResponseType.OK)
        source = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if source:
            folder = self.select_folder(_("Save ringtone to folder"))
            if folder:
                self.start(title, media.make_ringtone, source, folder)

    def open_firmware(self, _button):
        title = _("Inspect IPSW")
        dialog = Gtk.FileChooserDialog(title=title, transient_for=self,
                                       action=Gtk.FileChooserAction.OPEN)
        dialog.add_button(_("_Cancel"), Gtk.ResponseType.CANCEL)
        dialog.add_button(_("_Inspect"), Gtk.ResponseType.OK)
        firmware_files = Gtk.FileFilter()
        firmware_files.set_name(_("iOS firmware"))
        firmware_files.add_pattern("*.[iI][pP][sS][wW]")
        dialog.add_filter(firmware_files)
        chosen = dialog.get_filename() if dialog.run() == Gtk.ResponseType.OK else None
        dialog.destroy()
        if chosen:
            self.start(title, firmware.inspect_ipsw, chosen, self.devices.get_active_id())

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
        self.populating_devices = True
        self.devices.remove_all()
        for udid in devices:
            label = _("Device ending in %s") % udid[-8:]
            self.devices.append(udid, label)
        if len(devices) == 1:
            self.devices.set_active(0)
        elif selected in devices:
            self.devices.set_active_id(selected)
        self.populating_devices = False
        self.output.get_buffer().set_text(
            _("Unlock and connect your iPhone or iPad using a USB cable.")
            if not devices else _("Select a device and an action.")
        )
        self.status.set_text(_("USB devices found: %d") % len(devices))
        if self.devices.get_active_id() is not None:
            self.load_overview()
        else:
            self.reset_overview(_("Select a connected USB device.") if devices else
                                _("Unlock and connect your iPhone or iPad using a USB cable."))
            self.pages.set_visible_child_name("overview")

    def start(self, label, handler, *arguments, on_success=None):
        if self.cancel is not None:
            return
        cancel = threading.Event()
        self.cancel = cancel
        self.spinner.start()
        self.status.set_text(label)
        self.output.get_buffer().set_text("")
        if on_success is None:
            self.pages.set_visible_child_name("activity")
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
            self.pages.set_visible_child_name("activity")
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
    def activate(application):
        window = application.get_active_window()
        if window is None:
            style = Gtk.CssProvider()
            style.load_from_path(str(Path(__file__).with_name("style.css")))
            Gtk.StyleContext.add_provider_for_screen(
                Gdk.Screen.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            window = Window(application)
        window.present()

    app.connect("activate", activate)
    return app.run([])


if __name__ == "__main__":
    raise SystemExit(main())
