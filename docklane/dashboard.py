"""Read-only data for the device overview and battery details."""

from dataclasses import dataclass
from gettext import gettext as _

from . import device, parts


@dataclass(frozen=True)
class Dashboard:
    title: str
    device: list[tuple[str, str]]
    battery: list[tuple[str, str]]
    storage: list[tuple[str, str]]
    charge: float | None
    storage_used: float | None
    battery_notes: list[str]
    product_type: str | None = None


def overview(udid, cancel=None):
    fields = parts.reported_device_fields(udid, None, cancel)
    status = parts.read_payload(
        "ideviceinfo", udid, "-x", "-q", "com.apple.mobile.battery", cancel=cancel,
    )
    status = status if isinstance(status, dict) else {}
    readings, metrics, notices, _registry_model = parts.read_parts(udid, cancel, battery_only=True)
    device.check_cancelled(cancel)
    unavailable = _("Unavailable")

    identity = [
        (label, fields.get(key) or unavailable)
        for key, label in (
            ("ProductType", _("Model identifier")),
            ("RegulatoryModelNumber", _("Model number (A-number)")),
            ("ProductVersion", _("iOS version")),
            ("BuildVersion", _("iOS build")),
            ("ModelNumber", _("Sales model")),
            ("RegionInfo", _("Sales region")),
            ("ActivationState", _("Activation state")),
        )
    ]
    charge = status.get("BatteryCurrentCapacity")
    charge = charge if type(charge) is int and 0 <= charge <= 100 else None
    charging = status.get("BatteryIsCharging")
    battery = [
        (_("Charge level"), _("%d%%") % charge if charge is not None else unavailable),
        (_("Charging"), {True: _("Yes"), False: _("No")}[charging]
         if type(charging) is bool else unavailable),
    ]
    for key, label, template in (
        ("MaximumCapacityPercent", _("Maximum capacity"), "%d%%"),
        ("CycleCount", _("Charge cycles"), "%d"),
        ("DesignCapacity", _("Design capacity"), _("%d mAh")),
        ("NominalChargeCapacity", _("Nominal capacity"), _("%d mAh")),
    ):
        value = metrics.get(key)
        battery.append((label, template % value if value is not None else unavailable))
    battery.append((_("Battery serial"), readings.get("battery") or unavailable))

    capacity = fields.get("TotalDataCapacity")
    free = fields.get("TotalDataAvailable")
    used = (capacity - free) / capacity if capacity and free is not None and free <= capacity else None
    storage = [
        (label, _("%.1f GB") % (fields[key] / 10**9) if key in fields else unavailable)
        for key, label in (
            ("TotalDiskCapacity", _("Device capacity")),
            ("TotalDataCapacity", _("Data volume capacity")),
            ("TotalDataAvailable", _("Available data space")),
        )
    ]

    return Dashboard(
        fields.get("DeviceName") or fields.get("ProductType") or _("iPhone or iPad"),
        identity, battery, storage, charge / 100 if charge is not None else None, used, notices,
        fields.get("ProductType"),
    )
