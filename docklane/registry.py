"""Isolated, read-only IORegistry class queries through libimobiledevice."""

from ctypes import CDLL, POINTER, byref, c_char_p, c_uint32, c_void_p, string_at
from ctypes.util import find_library
import sys

from .device import valid_udid


BATTERY_CLASSES = ("IOPMPowerSource", "AppleSmartBatteryPack")


def read_battery_class(udid, entry_class):
    if not valid_udid(udid) or entry_class not in BATTERY_CLASSES:
        raise ValueError("Invalid device or battery registry class.")

    mobile = CDLL(find_library("imobiledevice-1.0") or "libimobiledevice-1.0.so.6")
    plist = CDLL(find_library("plist-2.0") or "libplist-2.0.so.4")
    handle = c_void_p
    output_handle = POINTER(handle)
    mobile.idevice_new.argtypes = [output_handle, c_char_p]
    mobile.idevice_free.argtypes = [handle]
    mobile.diagnostics_relay_client_start_service.argtypes = [handle, output_handle, c_char_p]
    mobile.diagnostics_relay_client_free.argtypes = [handle]
    mobile.diagnostics_relay_query_ioregistry_entry.argtypes = [
        handle, c_char_p, c_char_p, output_handle,
    ]
    plist.plist_to_xml.argtypes = [handle, output_handle, POINTER(c_uint32)]
    plist.plist_to_xml.restype = None
    plist.plist_free.argtypes = [handle]
    plist.plist_free.restype = None
    release_buffer = getattr(plist, "plist_mem_free", None) or CDLL(None).free
    release_buffer.argtypes = [handle]
    release_buffer.restype = None

    phone, relay, result, xml = (handle() for _index in range(4))
    length = c_uint32()
    try:
        status = mobile.idevice_new(byref(phone), udid.encode("ascii"))
        if status or not phone:
            raise RuntimeError(f"USB device lookup failed ({status}).")
        status = mobile.diagnostics_relay_client_start_service(phone, byref(relay), b"Docklane")
        if status or not relay:
            raise RuntimeError(f"Could not open diagnostics relay ({status}).")
        status = mobile.diagnostics_relay_query_ioregistry_entry(
            relay, None, entry_class.encode("ascii"), byref(result),
        )
        if status or not result:
            raise RuntimeError(f"No registry data for {entry_class} ({status}).")
        plist.plist_to_xml(result, byref(xml), byref(length))
        if not xml:
            raise RuntimeError(f"Could not decode registry data for {entry_class}.")
        return string_at(xml, length.value).rstrip(b"\x00")
    finally:
        if xml:
            release_buffer(xml)
        if result:
            plist.plist_free(result)
        if relay:
            mobile.diagnostics_relay_client_free(relay)
        if phone:
            mobile.idevice_free(phone)


if __name__ == "__main__":
    try:
        sys.stdout.buffer.write(read_battery_class(*sys.argv[1:]))
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
        sys.exit(str(error))
