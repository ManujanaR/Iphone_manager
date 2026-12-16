"""Catch drift in the actual installed public dependency in packaged CI."""

import inspect

import pytest


def test_pinned_adapter_api_exists():
    pymobiledevice3 = pytest.importorskip("pymobiledevice3")
    assert pymobiledevice3 is not None
    from pymobiledevice3 import usbmux
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.services.afc import AfcService
    from pymobiledevice3.services.crash_reports import CrashReportsManager
    from pymobiledevice3.services.diagnostics import DiagnosticsService
    from pymobiledevice3.services.installation_proxy import InstallationProxyService
    from pymobiledevice3.services.mobilebackup2 import Mobilebackup2Service
    from pymobiledevice3.services.os_trace import OsTraceService
    from pymobiledevice3.services.screenshot import ScreenshotService

    assert {"serial", "connection_type", "pair_timeout"} <= inspect.signature(create_using_usbmux).parameters.keys()
    assert callable(usbmux.create_mux) and callable(usbmux.list_devices)
    for cls, names in (
        (AfcService, ("listdir", "stat", "fopen", "fread", "fclose", "push", "rename", "rm_single")),
        (CrashReportsManager, ("pull",)),
        (DiagnosticsService, ("info", "ioregistry", "restart")),
        (InstallationProxyService, ("get_apps", "install_from_local", "uninstall")),
        (Mobilebackup2Service, ("backup",)),
        (OsTraceService, ("syslog",)),
        (ScreenshotService, ("take_screenshot",)),
    ):
        assert all(callable(getattr(cls, name)) for name in names)
