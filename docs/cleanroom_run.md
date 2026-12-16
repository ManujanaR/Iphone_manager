# Run the clean-room preview

Install the distribution's Python 3, PyGObject for GTK 3, GTK 3 introspection data, and usbmuxd packages. Use the system Python to make the host GTK bindings visible:

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install '.[test]'
.venv/bin/python -m pytest
.venv/bin/docklane-next
```

On Fedora the GTK binding package is `python3-gobject`. On Debian and Ubuntu install `python3-gi` and `gir1.2-gtk-3.0`. On Arch install `python-gobject` and `gtk3`. Keep the host usbmuxd service available. No application account is required.

The desktop starts in English. The UI translation template is `locale/docklane-next.pot`. Compile translated catalogs to `docklane-next.mo` under the language's `LC_MESSAGES` directory.

Connect and unlock your iPhone or iPad, select it, and use **Pair** when requested. **Info & Verification** generates the report and exports JSON. **Photos & Files** browses the ordinary AFC media namespace and exports one selected file. **Backup & Flash** offers local backup, local IPSW inspection, and advisory firmware catalog lookup. **Toolbox** exposes device log streaming, screenshots, and non-erasing crash-report export when the selected device provides those services.

AFC writes, app changes, reboot, recovery, backup restore, and signed firmware restore backend entry points remain gated for lab use. Firmware restore delegates signing and restore to the pinned upstream tool with an explicit target ECID. Factory comparison and the AppImage release remain pending. The clean-room GitHub workflow builds wheels and checks the six planned OS/CPU combinations. A Python wheel requires the host Python/GTK runtime and is not a self-contained AppImage.
