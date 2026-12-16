"""Read component serials and compare them with a reference from the same phone."""

from gettext import gettext as _
import json
import os
from pathlib import Path
import plistlib
import re
import sys
from xml.parsers.expat import ExpatError

from . import device
from .registry import BATTERY_CLASSES


def part_queries():
    return (
        (("ioregentry", "AppleSmartBattery"), (
            ("battery", _("Battery"), ("BatterySerialNumber", "Serial")),
        )),
        (("ioreg", "IODeviceTree"), (
            ("display", _("Display"), ("raw-panel-serial-number",)),
        )),
        (("ioreg", "IOService"), (
            ("front_camera", _("Front camera"), ("FrontCameraModuleSerialNumString",)),
            ("rear_camera", _("Rear camera"), ("BackCameraModuleSerialNumString",)),
        )),
    )


def serial_value(value):
    if isinstance(value, bytes):
        value = value.rstrip(b"\0").decode("ascii", errors="replace")
    if not isinstance(value, str):
        return None
    value = value.strip().upper()
    if value in {"UNKNOWN", "UNAVAILABLE"} or not value.strip("0-"):
        return None
    if re.fullmatch(r"[A-Z0-9][A-Z0-9-]{4,63}", value):
        return value
    return None


def registry_properties(node):
    stack = [node]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            yield value
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)


def component_serial(properties, keys):
    for key in keys:
        values = {serial_value(entry.get(key)) for entry in properties}
        values.discard(None)
        if len(values) == 1:
            return values.pop(), False
        if values:
            return None, True
    return None, False


def class_battery_serial(udid, cancel):
    notices = []
    for entry_class in BATTERY_CLASSES:
        try:
            output = device.run_tool(
                [sys.executable, "-m", "docklane.registry", udid, entry_class],
                cancel=cancel, timeout=15,
            )
            properties = list(registry_properties(plistlib.loads(output.encode())))
        except device.Cancelled:
            raise
        except device.DeviceError as error:
            notices.append(str(error))
            continue
        except (ValueError, plistlib.InvalidFileException, ExpatError):
            continue
        serial, conflict = component_serial(properties, ("BatterySerialNumber", "Serial"))
        if serial:
            return serial, []
        if conflict:
            notices.append(_("Conflicting serials from %s.") % entry_class)
    return None, list(dict.fromkeys(notices))


def read_parts(udid, cancel):
    if not device.valid_udid(udid):
        raise device.DeviceError(_("Select a connected USB device."))
    readings = {}
    notices = []
    battery_notices = []
    for arguments, components in part_queries():
        query_notices = battery_notices if arguments[0] == "ioregentry" else notices
        labels = ", ".join(label for _part, label, _keys in components)
        try:
            output = device.device_command("idevicediagnostics", udid, *arguments, cancel=cancel)
            properties = list(registry_properties(plistlib.loads(output.encode())))
        except device.Cancelled:
            raise
        except device.DeviceError as error:
            detail = re.sub(re.escape(udid), _("[device ID]"), str(error), flags=re.IGNORECASE)
            query_notices.append(_("Could not read hardware data for %(parts)s: %(error)s") %
                                 {"parts": labels, "error": detail})
            continue
        except (ValueError, plistlib.InvalidFileException, ExpatError):
            query_notices.append(_("Diagnostics returned unreadable data for %s.") % labels)
            continue
        for part, label, keys in components:
            serial, conflict = component_serial(properties, keys)
            if serial:
                readings[part] = serial
            elif conflict:
                query_notices.append(_("Diagnostics returned conflicting serials for %s.") % label)
            else:
                query_notices.append(_("Diagnostics returned no usable serial for %s.") % label)
    if "battery" not in readings:
        battery_serial, errors = class_battery_serial(udid, cancel)
        if battery_serial:
            readings["battery"] = battery_serial
        else:
            notices.extend(battery_notices)
            if errors:
                notices.append(_("Battery class lookup: %s") % " ".join(errors))
    device.check_cancelled(cancel)
    return readings, notices


def load_reference(path, udid):
    try:
        with Path(path).open(encoding="utf-8") as source:
            reference = json.loads(source.read(16385))
        if (not isinstance(reference, dict) or reference.get("version") != 1
                or not isinstance(reference.get("parts"), dict)):
            raise ValueError
    except (OSError, ValueError, RecursionError) as error:
        raise device.DeviceError(_("Could not read the Docklane parts reference.")) from error
    if reference.get("device_id") != udid:
        raise device.DeviceError(_("This reference belongs to a different iPhone."))
    return reference["parts"]


def reported_device_fields(udid, cancel):
    values = {}
    for arguments in (("-x",), ("-x", "-q", "com.apple.disk_usage")):
        try:
            data = device.device_command("ideviceinfo", udid, *arguments, cancel=cancel)
            fields = plistlib.loads(data.encode())
        except device.Cancelled:
            raise
        except (device.DeviceError, ValueError, plistlib.InvalidFileException, ExpatError):
            continue
        if isinstance(fields, dict):
            values.update(fields)

    lines = [_("Device-reported values")]
    for key, label in (
        ("ProductType", _("Model identifier")), ("HardwareModel", _("Hardware model")),
        ("DeviceColor", _("Device color code")),
        ("DeviceEnclosureColor", _("Enclosure color code")), ("ModelNumber", _("Sales model")),
        ("RegionInfo", _("Sales region")), ("ProductVersion", _("iOS version")),
        ("SerialNumber", _("Device serial")), ("MLBSerialNumber", _("Logic board serial")),
        ("WiFiAddress", _("Wi-Fi address")), ("BluetoothAddress", _("Bluetooth address")),
        ("EthernetAddress", _("Ethernet address")),
    ):
        value = values.get(key)
        lines.append(f"{label}: {value if isinstance(value, str) and value else _('Unavailable')}")
    capacity = values.get("TotalDiskCapacity")
    size = _("%.1f GB") % (capacity / 10**9) if type(capacity) is int and capacity > 0 else _("Unavailable")
    lines.append(f"{_('Storage capacity')}: {size}")
    return lines


def report(udid, reference_path=None, cancel=None):
    reference = load_reference(reference_path, udid) if reference_path else {}
    readings, notices = read_parts(udid, cancel)
    if reference_path:
        lines = [_("Comparison with a saved reference. A serial match cannot prove authenticity."), ""]
    else:
        lines = [_("Current readings. A saved reference is needed to detect changes."), ""]
    for _arguments, components in part_queries():
        for part, label, _keys in components:
            reading = readings.get(part)
            previous = serial_value(reference.get(part))
            if reading and previous:
                status = _("Matches reference") if reading == previous else _("Differs from reference")
            else:
                status = _("Unverifiable")
            lines.append(_("%(part)s: %(serial)s — %(status)s") % {
                "part": label, "serial": reading or _("Unavailable"), "status": status,
            })
            if previous:
                lines.append(_("  Reference serial: %s") % previous)
    lines.extend(["", *reported_device_fields(udid, cancel), "", *notices,
                  _("On iPhone: Settings → General → About → Parts and Service History.")])
    return "\n".join(lines)


def save_reference(udid, path, cancel=None):
    readings, notices = read_parts(udid, cancel)
    if not readings:
        raise device.DeviceError("\n".join([
            _("No component serials were available to save."),
            "",
            *notices,
        ]))
    document = json.dumps({"version": 1, "device_id": udid, "parts": readings}, indent=2) + "\n"
    with open(path, "x", encoding="utf-8",
              opener=lambda filename, flags: os.open(filename, flags, 0o600)) as target:
        target.write(document)
    return _("Saved parts reference to %s") % path
