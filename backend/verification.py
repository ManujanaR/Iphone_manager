"""Read device telemetry and compare explicitly sourced observations."""

from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .transport import BackendError, device_id, session


IDENTITY = {
    "DeviceName": "Device name", "ProductType": "Model identifier",
    "RegulatoryModelNumber": "Model number (A-number)", "ProductVersion": "iOS version",
    "BuildVersion": "iOS build", "HardwareModel": "Hardware model", "ModelNumber": "Sales model",
    "RegionInfo": "Sales region", "ActivationState": "Activation state",
    "DeviceColor": "Device color code", "DeviceEnclosureColor": "Enclosure color code",
    "SerialNumber": "Device serial", "MLBSerialNumber": "Logic board serial",
    "UniqueChipID": "ECID", "UniqueDeviceID": "UDID", "WiFiAddress": "Wi-Fi address",
    "BluetoothAddress": "Bluetooth address",
}
STORAGE = {
    "TotalDiskCapacity": "Storage capacity", "TotalDataCapacity": "Data volume capacity",
    "TotalDataAvailable": "Available space",
}
BATTERY = {
    "BatteryCurrentCapacity": "Charge (%)", "BatteryIsCharging": "Charging",
    "CycleCount": "Charge cycles", "DesignCapacity": "Design capacity (mAh)",
    "NominalChargeCapacity": "Nominal capacity (mAh)", "MaximumCapacityPercent": "Maximum capacity (%)",
    "AppleRawMaxCapacity": "Raw maximum capacity", "Temperature": "Temperature (raw)",
}
COMPONENTS = {
    "battery": "Battery serial", "front_camera": "Front camera serial",
    "rear_camera": "Rear camera serial", "display": "Display serial",
}
MUTABLE = {"DeviceName", "ProductVersion", "BuildVersion", "ActivationState",
           "TotalDataAvailable", *BATTERY}


def scalar(value):
    if isinstance(value, bytes):
        try:
            value = value.rstrip(b"\x00").decode("ascii")
        except UnicodeDecodeError:
            return None
    if isinstance(value, str):
        return value.strip() or None
    return value if type(value) in (int, bool) else None


def reading(key, value):
    result = scalar(value)
    if key.endswith("SerialNumber") or key in COMPONENTS:
        if not isinstance(result, str) or not result.isascii():
            return None
        result = result.upper()
        if result in {"UNKNOWN", "UNAVAILABLE", "N/A"} or not result.strip("0-"):
            return None
        return result
    if key == "RegulatoryModelNumber":
        return result if isinstance(result, str) and len(result) == 5 and result[0] == "A" and result[1:].isascii() and result[1:].isdigit() else None
    if key in STORAGE:
        minimum = int(key != "TotalDataAvailable")
        return result if type(result) is int and minimum <= result < 10**16 else None
    if key in {"BatteryCurrentCapacity", "MaximumCapacityPercent"}:
        return result if type(result) is int and 0 <= result <= 100 else None
    return result


def nested_values(node, keys):
    pending = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                if key in keys:
                    yield key, value
                elif isinstance(value, (list, dict)):
                    pending.append(value)
        elif isinstance(current, list):
            pending.extend(item for item in current if isinstance(item, (dict, list)))


def uniquely_reported(node, keys, field):
    for key in keys:
        values = {reading(field, value) for _, value in nested_values(node, {key})}
        values.discard(None)
        if values:
            return values.pop() if len(values) == 1 else None
    return None


async def optional_value(client, domain=None, key=None):
    from pymobiledevice3.exceptions import GetProhibitedError, MissingValueError
    try:
        return await client.get_value(domain=domain, key=key)
    except (GetProhibitedError, MissingValueError):
        return None


async def collect(identifier):
    from pymobiledevice3.exceptions import PyMobileDevice3Exception
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    async with session(identifier) as client:
        root = await client.get_value()
        disk = await optional_value(client, "com.apple.disk_usage")
        battery = await optional_value(client, "com.apple.mobile.battery")
        root = root if isinstance(root, dict) else {}
        if not reading("RegulatoryModelNumber", root.get("RegulatoryModelNumber")):
            root["RegulatoryModelNumber"] = await optional_value(client, key="RegulatoryModelNumber")
        fields = {key: reading(key, root.get(key)) for key in IDENTITY}
        fields.update({key: reading(key, disk.get(key)) if isinstance(disk, dict) else None for key in STORAGE})
        fields.update({key: reading(key, battery.get(key)) if isinstance(battery, dict) else None for key in BATTERY})
        sources = {key: "Lockdown" for key in fields}
        notices = []
        try:
            async with DiagnosticsService(client) as diagnostics:
                async def optional_diagnostics(call):
                    try:
                        return await call
                    except PyMobileDevice3Exception:
                        return None

                gauge = await optional_diagnostics(diagnostics.info("GasGauge"))
                for key in BATTERY:
                    if fields[key] is None:
                        fields[key] = uniquely_reported(gauge, (key,), key)
                        if fields[key] is not None:
                            sources[key] = "GasGauge"
                for battery_class in ("IOPMPowerSource", "AppleSmartBatteryPack"):
                    info = await optional_diagnostics(diagnostics.ioregistry(ioclass=battery_class))
                    serial = uniquely_reported(info, ("BatterySerialNumber", "Serial"), "battery")
                    if serial:
                        fields["battery"] = serial
                        sources["battery"] = f"IORegistry: {battery_class}"
                        break
                for plane, component_keys in (
                    ("IODeviceTree", {"display": ("raw-panel-serial-number",)}),
                    ("IOService", {
                        "front_camera": ("FrontCameraModuleSerialNumString",),
                        "rear_camera": ("BackCameraModuleSerialNumString",),
                    }),
                ):
                    registry = await optional_diagnostics(diagnostics.ioregistry(plane=plane))
                    for component, keys in component_keys.items():
                        value = uniquely_reported(registry, keys, component)
                        if value is not None:
                            fields[component], sources[component] = value, f"IORegistry: {plane}"
                    if plane == "IODeviceTree" and fields["RegulatoryModelNumber"] is None:
                        number = uniquely_reported(registry, ("regulatory-model-number",), "RegulatoryModelNumber")
                        if number is not None:
                            fields["RegulatoryModelNumber"] = number
                            sources["RegulatoryModelNumber"] = "IORegistry: IODeviceTree"
        except PyMobileDevice3Exception:
            notices.append("The device did not provide diagnostics relay readings.")
    return fields, sources, notices


def load_reference(path, identifier):
    with Path(path).open("rb") as source:
        payload = source.read(64 * 1024 + 1)
    if len(payload) > 64 * 1024:
        raise BackendError("The saved reference is too large.")
    try:
        document = json.loads(payload)
    except (ValueError, RecursionError) as exc:
        raise BackendError("The saved reference is unreadable.") from exc
    if not isinstance(document, dict) or document.get("version") not in (1, 2):
        raise BackendError("This reference format is unsupported.")
    saved_id = document.get("device_id")
    if not isinstance(saved_id, str) or saved_id.replace("-", "").casefold() != identifier.replace("-", "").casefold():
        raise BackendError("The saved reference belongs to a different iPhone or iPad.")
    hardware, components = document.get("device", {}), document.get("parts", {})
    if not isinstance(hardware, dict) or not isinstance(components, dict):
        raise BackendError("The saved reference has invalid fields.")
    return {**{key: hardware.get(key) for key in IDENTITY | STORAGE},
            **{key: components.get(key) for key in COMPONENTS}}


def make_report(identifier, fields, sources, previous=None, notices=()):
    device_id(identifier)
    previous = previous or {}
    rows = []
    for key, label in (IDENTITY | STORAGE | BATTERY | COMPONENTS | {"JailbreakStatus": "Jailbreak status"}).items():
        current = reading(key, fields.get(key))
        reference = None if key in MUTABLE else reading(key, previous.get(key))
        if current is None:
            outcome = "unverifiable"
        elif key in MUTABLE:
            outcome = "read"
        elif reference is None:
            outcome = "no_reference"
        else:
            outcome = "unchanged" if type(current) is type(reference) and current == reference else "changed"
        rows.append({
            "key": key, "label": label, "value": current, "reference": reference,
            "source": sources.get(key) if current is not None else None, "result": outcome,
        })
    return {
        "schema_version": 1, "device_id": identifier, "captured_at": datetime.now(timezone.utc).isoformat(),
        "comparison": "local_reference" if previous else None, "rows": rows, "notices": list(notices),
    }


async def report(identifier, reference=None):
    device_id(identifier)
    previous = load_reference(reference, identifier) if reference else {}
    fields, sources, notices = await collect(identifier)
    return make_report(identifier, fields, sources, previous, notices)


def save_json(path, document):
    # Publish without replacing an earlier user file, even if it appeared during the write.
    path = Path(path)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            json.dump(document, stream, indent=2)
            stream.write("\n")
            stream.flush()
            path.hardlink_to(staged)
        finally:
            staged.unlink(missing_ok=True)


def save_reference(path, report_data):
    values = {row["key"]: row["value"] for row in report_data["rows"] if row["value"] is not None}
    fields = {key: values[key] for key in IDENTITY | STORAGE if key in values and key not in MUTABLE}
    parts = {key: values[key] for key in COMPONENTS if key in values}
    if not fields and not parts:
        raise BackendError("No stable device or component values are available to save.")
    save_json(path, {"version": 2, "device_id": report_data["device_id"], "device": fields, "parts": parts})
