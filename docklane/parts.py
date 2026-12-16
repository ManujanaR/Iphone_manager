"""Read component serials and compare them with a reference from the same phone."""

from dataclasses import dataclass
from datetime import datetime
from gettext import gettext as _
from html import escape
import json
import os
from pathlib import Path
import plistlib
import re
import sys
from xml.parsers.expat import ExpatError

from . import device
from .registry import BATTERY_CLASSES


@dataclass(frozen=True)
class VerificationReport:
    rows: list[tuple[str, str, str, str]]
    notes: list[str]
    captured_at: str


def report_columns():
    return _("Check"), _("Saved reference"), _("Current reading"), _("Result")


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


def battery_metrics(properties):
    readings = {}
    for key, maximum in (
        ("CycleCount", 100_000), ("MaximumCapacityPercent", 100),
        ("DesignCapacity", 100_000), ("NominalChargeCapacity", 100_000),
    ):
        values = {value for entry in properties if type(value := entry.get(key)) is int
                  and 0 <= value <= maximum}
        if len(values) == 1:
            value = values.pop()
            if value or key == "CycleCount":
                readings[key] = value
    return readings


def class_battery_serial(udid, cancel):
    notices = []
    metrics = {}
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
        reported_metrics = battery_metrics(properties)
        if serial:
            return serial, reported_metrics, []
        if not metrics:
            metrics = reported_metrics
        if conflict:
            notices.append(_("Conflicting serials from %s.") % entry_class)
    return None, metrics, list(dict.fromkeys(notices))


def read_parts(udid, cancel):
    if not device.valid_udid(udid):
        raise device.DeviceError(_("Select a connected USB device."))
    readings = {}
    metrics = {}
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
        if arguments[0] == "ioregentry":
            metrics = battery_metrics(properties)
        for part, label, keys in components:
            serial, conflict = component_serial(properties, keys)
            if serial:
                readings[part] = serial
            elif conflict:
                query_notices.append(_("Diagnostics returned conflicting serials for %s.") % label)
            else:
                query_notices.append(_("Diagnostics returned no usable serial for %s.") % label)
    if "battery" not in readings:
        battery_serial, extra_metrics, errors = class_battery_serial(udid, cancel)
        if extra_metrics and (battery_serial or not metrics):
            metrics = extra_metrics
        if battery_serial:
            readings["battery"] = battery_serial
        else:
            notices.extend(battery_notices)
            if errors:
                notices.append(_("Battery class lookup: %s") % " ".join(errors))
    device.check_cancelled(cancel)
    return readings, metrics, notices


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

    readings = []
    for key, label in (
        ("DeviceName", _("Device name")), ("ProductType", _("Model identifier")),
        ("HardwareModel", _("Hardware model")), ("RegulatoryModelNumber", _("Model number")),
        ("DeviceColor", _("Device color code")),
        ("DeviceEnclosureColor", _("Enclosure color code")), ("ModelNumber", _("Sales model")),
        ("RegionInfo", _("Sales region")), ("ProductVersion", _("iOS version")),
        ("BuildVersion", _("iOS build")), ("ActivationState", _("Activation state")),
        ("SerialNumber", _("Device serial")), ("MLBSerialNumber", _("Logic board serial")),
        ("WiFiAddress", _("Wi-Fi address")), ("BluetoothAddress", _("Bluetooth address")),
        ("EthernetAddress", _("Ethernet address")),
    ):
        value = values.get(key)
        readings.append((label, value if isinstance(value, str) and value else None))
    capacity = values.get("TotalDiskCapacity")
    size = _("%.1f GB") % (capacity / 10**9) if type(capacity) is int and capacity > 0 else None
    return [*readings, (_("Storage capacity"), size)]


def report(udid, reference_path=None, cancel=None):
    reference = load_reference(reference_path, udid) if reference_path else {}
    readings, metrics, notices = read_parts(udid, cancel)
    unavailable = _("Unavailable")
    rows = [(label, "—", value or unavailable, _("Read") if value else unavailable)
            for label, value in reported_device_fields(udid, cancel)]
    for _arguments, components in part_queries():
        for part, label, _keys in components:
            reading = readings.get(part)
            previous = serial_value(reference.get(part))
            if reading and previous:
                status = _("Matches reference") if reading == previous else _("Differs from reference")
            elif reading:
                status = _("No reference")
            else:
                status = _("Unverifiable")
            rows.append((_("%s serial") % label, previous or "—", reading or unavailable, status))
    for key, label, template in (
        ("CycleCount", _("Battery charge cycles"), "%d"),
        ("MaximumCapacityPercent", _("Battery maximum capacity"), "%d%%"),
        ("DesignCapacity", _("Battery design capacity"), _("%d mAh")),
        ("NominalChargeCapacity", _("Battery nominal capacity"), _("%d mAh")),
    ):
        value = metrics.get(key)
        rows.append((label, "—", template % value if value is not None else unavailable,
                     _("Read") if value is not None else unavailable))
    notes = [
        _("Factory records are unavailable. A saved reference records an earlier reading from this iPhone."),
        _("On iPhone: Settings → General → About → Parts and Service History."),
        *notices,
    ]
    return VerificationReport(rows, notes, datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z"))


def write_private_file(path, contents):
    with open(path, "x", encoding="utf-8",
              opener=lambda filename, flags: os.open(filename, flags, 0o600)) as target:
        target.write(contents)


def save_report(report, path, cancel=None):
    device.check_cancelled(cancel)
    title = escape(_("Docklane device verification report"))
    headers = "".join(f"<th scope='col'>{escape(label)}</th>" for label in report_columns())
    rows = "".join(
        "<tr>" + f"<th scope='row'>{escape(label)}</th>"
        + "".join(f"<td>{escape(value)}</td>" for value in values) + "</tr>\n"
        for label, *values in report.rows
    )
    notes = "".join(f"<p>{escape(note)}</p>" for note in report.notes)
    write_private_file(path, f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{font: 1rem/1.5 system-ui, sans-serif; max-width: 66rem; margin: 2rem auto; padding: 0 1rem; color: #16242b}}
h1 {{margin-bottom: 0}}
table {{width: 100%; border-collapse: collapse; text-align: start}}
th, td {{padding: .45rem .65rem; border-bottom: 1px solid #d7e1e4; text-align: start; overflow-wrap: anywhere}}
thead {{background: #dceef0}}
tbody tr:nth-child(even) {{background: #f3f7f8}}
</style>
<h1>{title}</h1>
<p>{escape(report.captured_at)}</p>
<table><thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>
{notes}
""")
    return _("Saved verification report to %s") % path


def save_reference(udid, path, cancel=None):
    readings, _metrics, notices = read_parts(udid, cancel)
    if not readings:
        raise device.DeviceError("\n".join([
            _("No component serials were available to save."),
            "",
            *notices,
        ]))
    document = json.dumps({"version": 1, "device_id": udid, "parts": readings}, indent=2) + "\n"
    write_private_file(path, document)
    return _("Saved parts reference to %s") % path
