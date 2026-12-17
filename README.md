# Docklane

Docklane is an independent GTK desktop app for managing USB-connected iPhones and iPads on Linux. The clean-room preview supports pairing, device and battery information, hardware verification reports, installed app listing, media export, local backups, and device logs. Screenshot and crash-report access depends on the services the device exposes.

## Run on Linux

Install Python 3.11 or newer, the system PyGObject and GTK 3 packages, and usbmuxd. Then run these commands from the checkout.

```sh
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install '.[test]'
.venv/bin/docklane-next
```

Connect and unlock your device, select it in Docklane, and choose **Pair** if prompted. Choose a location outside this checkout for backups, exports, and verification reports.

See the [run guide](docs/cleanroom_run.md) for distribution-specific packages, tests, translations, and preview limitations. The [architecture specification](docs/3utools_architecture_spec.md) documents the device protocols and supported workflows. Factory part matching is pending, and restore and flashing require lab mode.

Docklane is released under [GPL-3.0-only](COPYING.GPL-3). See the [licensing notice](COPYING.cleanroom) for scope.
