# Docklane

Docklane is an independent Linux desktop manager for USB-connected iPhones and iPads. It currently covers pairing, device information, installed app listing, read-only diagnostics, photo and media export, and local backups. See [reference evidence and compatibility](COMPATIBILITY.md) for the verification status.

**Early development.** The backend tests use fixtures. Live iPhone testing and the Fedora and Ubuntu package matrix are pending. Device restore and erase are unavailable.

## Run from the checkout

```sh
git clone git@github.com:ManujanaR/Iphone_manager.git
cd Iphone_manager
```

On Fedora 44:

```sh
sudo dnf install python3-gobject gtk3 usbmuxd libimobiledevice-utils ifuse fuse3 ideviceinstaller
python3 -m docklane
```

On Ubuntu 26.04 LTS:

```sh
sudo apt install python3-gi gir1.2-gtk-3.0 usbmuxd libimobiledevice-utils ifuse fuse3 ideviceinstaller
python3 -m docklane
```

Connect and unlock the device, select **Refresh**, then pair and accept the trust prompt on the device. Exports and backups each create a new private folder in your chosen destination. Incomplete operations keep a folder ending in `.partial`. Docklane uses the phone's existing backup encryption setting. Choose a destination outside the checkout for phone data.

**Overview** shows the selected device, storage, battery charge, and battery details. **Toolbox** contains device actions, media export and local backups, verification, screenshot capture on devices that already expose the screenshot service, and local M4R ringtone creation with FFmpeg. **Firmware** can inspect a local IPSW and check its listed device models. Flashing and signing checks are pending.

## Device verification report

Choose **Verification report** to view device details, component serials, and battery statistics in a table. Use **Save HTML report** to open or print a copy in a browser. The report can include device and component serials and network addresses.

To compare model information, device identifiers, and part serials over time, use **Save verification reference** on the main window. In the verification report, use **Compare reference** and select the JSON for the same iPhone. The report marks readings with a saved value as **Changed** or **Unchanged**. Older JSON files still compare the component serials they contain.

The report reads the device's regulatory A-number separately from its sales model. If the A-number is unavailable over USB, find it on the iPhone under **Settings → General → About** by tapping **Model Number**. [Apple Support](https://support.apple.com/en-us/106343)

The reference records the hardware at the time you save it. It cannot establish what shipped from the factory or detect changes made before the saved reading. On supported iPhones, check **Settings → General → About → Parts and Service History** for Apple's repair records. [Apple Support](https://support.apple.com/en-us/102658)

## Build and translate

- `make test` runs the backend fixtures without a phone.
- `make deb` builds the DEB with GNU `tar` and `ar`. `make rpm` builds the RPM from the current Git commit with `rpmbuild`. Packages use system-provided GTK and iOS tooling and support both x86-64 and ARM64. The package workflow checks the four distro and CPU combinations when run on GitHub.
- `make translations` updates the gettext template. Add a language as `locale/<language>.po`, then rebuild and install. The app uses the system locale and defaults to English when a translation is unavailable.
