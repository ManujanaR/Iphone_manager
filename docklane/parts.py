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


def model_number(value):
    code = serial_value(value)
    return code if code and re.fullmatch(r"A[0-9]{4}", code) else None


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


def read_parts(udid, cancel, *, battery_only=False):
    if not device.valid_udid(udid):
        raise device.DeviceError(_("Select a connected USB device."))
    readings = {}
    metrics = {}
    notices = []
    battery_notices = []
    registry_model = None
    queries = part_queries()
    for arguments, components in queries[:1] if battery_only else queries:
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
        elif arguments[1] == "IODeviceTree":
            models = {model_number(entry.get("regulatory-model-number")) for entry in properties}
            models.discard(None)
            if len(models) == 1:
                registry_model = models.pop()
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
    return readings, metrics, notices, registry_model


def load_reference(path, udid):
    try:
        with Path(path).open(encoding="utf-8") as source:
            reference = json.loads(source.read(16385))
        if (not isinstance(reference, dict) or reference.get("version") not in (1, 2)
                or not isinstance(reference.get("parts"), dict)
                or not isinstance(reference.get("device", {}), dict)):
            raise ValueError
    except (OSError, ValueError, RecursionError) as error:
        raise device.DeviceError(_("Could not read the Docklane parts reference.")) from error
    if reference.get("device_id") != udid:
        raise device.DeviceError(_("This reference belongs to a different iPhone."))
    return reference["parts"], reference.get("device", {})


def read_payload(tool, udid, *args, cancel):
    try:
        data = device.device_command(tool, udid, *args, cancel=cancel)
        return plistlib.loads(data.encode())
    except device.Cancelled:
        raise
    except (device.DeviceError, ValueError, plistlib.InvalidFileException, ExpatError):
        return None


def device_fields():
    return (
        ("DeviceName", _("Device name"), False), ("ProductType", _("Model identifier"), True),
        ("HardwareModel", _("Hardware model"), True), ("RegulatoryModelNumber", _("Model number (A-number)"), True),
        ("DeviceColor", _("Device color code"), True), ("DeviceEnclosureColor", _("Enclosure color code"), True),
        ("ModelNumber", _("Sales model"), True), ("RegionInfo", _("Sales region"), True),
        ("ProductVersion", _("iOS version"), False), ("BuildVersion", _("iOS build"), False),
        ("ActivationState", _("Activation state"), False), ("SerialNumber", _("Device serial"), True),
        ("MLBSerialNumber", _("Logic board serial"), True), ("WiFiAddress", _("Wi-Fi address"), True),
        ("BluetoothAddress", _("Bluetooth address"), True), ("EthernetAddress", _("Ethernet address"), True),
        ("TotalDiskCapacity", _("Storage capacity"), True),
        ("TotalDataCapacity", _("Data volume capacity"), False),
        ("TotalDataAvailable", _("Available data space"), False),
        ("BatterySerialNumber", _("Battery serial (iOS-reported)"), True),
        ("FrontFacingCameraModuleSerialNumber", _("Front camera serial (iOS-reported)"), True),
        ("RearFacingCameraModuleSerialNumber", _("Rear camera serial (iOS-reported)"), True),
    )


def field_value(key, value):
    if key == "RegulatoryModelNumber":
        return model_number(value)
    if key in {"TotalDiskCapacity", "TotalDataCapacity", "TotalDataAvailable"}:
        minimum = 0 if key == "TotalDataAvailable" else 1
        return value if type(value) is int and minimum <= value < 10**16 else None
    if key.endswith("SerialNumber"):
        return serial_value(value)
    if isinstance(value, str):
        value = value.strip()
        if key.endswith("Address"):
            return value.upper().replace("-", ":") or None
        return value or None
    return None


def reported_device_fields(udid, registry_model, cancel):
    info = read_payload("ideviceinfo", udid, "-x", cancel=cancel)
    values = info if isinstance(info, dict) else {}
    disk = read_payload("ideviceinfo", udid, "-x", "-q", "com.apple.disk_usage", cancel=cancel)
    if isinstance(disk, dict):
        for key in ("TotalDiskCapacity", "TotalDataCapacity", "TotalDataAvailable"):
            if field_value(key, disk.get(key)) is not None:
                values[key] = disk[key]
    if not model_number(values.get("RegulatoryModelNumber")):
        direct = read_payload("ideviceinfo", udid, "-x", "-k", "RegulatoryModelNumber", cancel=cancel)
        values["RegulatoryModelNumber"] = model_number(direct) or registry_model

    keys = (
        "RegulatoryModelNumber", "regulatory-model-number", "MLBSerialNumber",
        "BatterySerialNumber", "FrontFacingCameraModuleSerialNumber", "RearFacingCameraModuleSerialNumber",
    )
    payload = read_payload("idevicediagnostics", udid, "mobilegestalt", *keys, cancel=cancel)
    properties = list(registry_properties(payload))
    for key in keys:
        field = "RegulatoryModelNumber" if key == "regulatory-model-number" else key
        if field_value(field, values.get(field)) is not None:
            continue
        observed = {field_value(field, entry.get(key)) for entry in properties}
        observed.discard(None)
        if len(observed) == 1:
            values[field] = observed.pop()
    return {key: value for key, _label, _stable in device_fields()
            if (value := field_value(key, values.get(key))) is not None}


def verification_row(label, reading, previous, compare=True, capacity=False):
    def display(value, missing):
        if value is None:
            return missing
        if not capacity:
            return value
        if previous is not None and reading is not None and reading != previous:
            return _("%(gigabytes).1f GB (%(bytes)d bytes)") % {
                "gigabytes": value / 10**9, "bytes": value,
            }
        return _("%.1f GB") % (value / 10**9)

    unavailable = _("Unavailable")
    if not compare:
        status = _("Read") if reading is not None else unavailable
    elif reading is None:
        status = _("Unverifiable")
    elif previous is None:
        status = _("No reference")
    else:
        status = _("Unchanged") if reading == previous else _("Changed")
    return label, display(previous, "—"), display(reading, unavailable), status


def report(udid, reference_path=None, cancel=None):
    reference, saved_device = load_reference(reference_path, udid) if reference_path else ({}, {})
    readings, metrics, notices, registry_model = read_parts(udid, cancel)
    current_device = reported_device_fields(udid, registry_model, cancel)
    unavailable = _("Unavailable")
    rows = [
        verification_row(label, current_device.get(key), field_value(key, saved_device.get(key)) if stable else None,
                         compare=stable, capacity=key in {"TotalDiskCapacity", "TotalDataCapacity", "TotalDataAvailable"})
        for key, label, stable in device_fields()
    ]
    for _arguments, components in part_queries():
        for part, label, _keys in components:
            reading = readings.get(part)
            previous = serial_value(reference.get(part))
            rows.append(verification_row(_("%s serial") % label, reading, previous))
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
        _("iOS-reported component serials come from device configuration. The hardware readings are listed separately."),
        _("On iPhone: Settings → General → About → Parts and Service History."),
        *notices,
    ]
    if "RegulatoryModelNumber" not in current_device:
        notes.append(_("For the A-number, open Settings → General → About and tap Model Number."))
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
    readings, _metrics, notices, registry_model = read_parts(udid, cancel)
    current = reported_device_fields(udid, registry_model, cancel)
    saved_device = {key: current[key] for key, _label, stable in device_fields() if stable and key in current}
    if not (readings or saved_device):
        raise device.DeviceError("\n".join([
            _("No device identifiers or component serials were available to save."),
            "",
            *notices,
        ]))
    document = json.dumps({
        "version": 2, "device_id": udid, "device": saved_device, "parts": readings,
    }, indent=2) + "\n"
    write_private_file(path, document)
    return _("Saved verification reference to %s") % path
