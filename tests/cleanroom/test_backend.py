import asyncio
from contextlib import asynccontextmanager
import json
import plistlib
import sys
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from backend import files, firmware, operations, transport, verification


PHONE = "00008110-000000000000000A"


class FakeClient:
    def __init__(self, paired=True):
        self.paired = paired
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True


def test_pair_requires_explicit_choice_and_targets_usb(monkeypatch):
    clients = []
    calls = []

    async def connect(**kwargs):
        calls.append(kwargs)
        clients.append(FakeClient(paired=kwargs["autopair"]))
        return clients[-1]

    monkeypatch.setattr(transport, "driver", lambda: (None, connect, RuntimeError))

    async def scenario():
        with pytest.raises(transport.BackendError, match="Select Pair"):
            async with transport.session(PHONE):
                pytest.fail("An unpaired session ran an operation")
        assert await transport.pair_device(PHONE) == "Trust established."

    asyncio.run(scenario())
    assert [call["autopair"] for call in calls] == [False, True]
    assert all(call["serial"] == PHONE and call["connection_type"] == "USB" for call in calls)
    assert all(client.closed for client in clients)


def test_usb_deduplicates_devices_and_ignores_network():
    one = SimpleNamespace(serial=PHONE, connection_type="USB")
    two = SimpleNamespace(serial="a" * 40, connection_type="Network")
    assert transport.usb_devices([one, two, one]) == (transport.Device(PHONE),)


def test_usb_listener_yields_detach_and_closes(monkeypatch):
    class Listener(FakeClient):
        async def listen(self):
            self.started = True

        async def receive_device_state_update(self):
            self.detached = True

    listener = Listener()
    listener.detached = False

    async def create_mux():
        return listener

    async def list_devices():
        return [] if listener.detached else [SimpleNamespace(serial=PHONE, connection_type="USB")]

    mux = SimpleNamespace(create_mux=create_mux, list_devices=list_devices)
    monkeypatch.setattr(transport, "driver", lambda: (mux, None, RuntimeError))

    async def scenario():
        stream = transport.watch_devices()
        assert await anext(stream) == (transport.Device(PHONE),)
        assert await anext(stream) == ()
        await stream.aclose()

    asyncio.run(scenario())
    assert listener.started and listener.closed


def test_device_report_tracks_sources_missing_and_numeric_zero():
    result = verification.make_report(
        PHONE, {"battery": "BATTERY123", "BatteryCurrentCapacity": 0,
                "CycleCount": 0, "Temperature": 2930, "ActivationState": "Activated"},
        {"battery": "IORegistry", "BatteryCurrentCapacity": "Lockdown"},
        {"battery": "another123", "front_camera": "CAMERA123"},
    )
    rows = {row["key"]: row for row in result["rows"]}
    assert rows["battery"]["result"] == "changed"
    assert rows["battery"]["source"] == "IORegistry"
    assert rows["front_camera"]["result"] == "unverifiable"
    assert rows["JailbreakStatus"]["value"] is None
    assert rows["BatteryCurrentCapacity"]["value"] == 0
    assert rows["Temperature"]["value"] == 2930


def test_nested_component_uses_only_agreeing_values():
    data = {"branches": [{"Serial": "BATTERY123"}, {"Serial": "battery123"}]}
    assert verification.uniquely_reported(data, ("Serial",), "battery") == "BATTERY123"
    data["branches"].append({"Serial": "different123"})
    assert verification.uniquely_reported(data, ("Serial",), "battery") is None


def test_registry_fields_survive_a_failed_battery_diagnostic(monkeypatch):
    class Missing(Exception):
        pass

    class Diagnostics(FakeClient):
        async def info(self, group):
            raise Missing(group)

        async def ioregistry(self, *, plane=None, ioclass=None):
            if ioclass:
                raise Missing(ioclass)
            if plane == "IODeviceTree":
                return {"regulatory-model-number": b"A2638\0", "raw-panel-serial-number": "DISPLAY123"}
            return {"FrontCameraModuleSerialNumString": "CAMERA123"}

    async def get_value(*, domain=None, key=None):
        if domain == "com.apple.mobile.battery":
            return {"BatteryCurrentCapacity": 15}
        return {}

    @asynccontextmanager
    async def connect(_identifier):
        yield SimpleNamespace(get_value=get_value)

    monkeypatch.setitem(sys.modules, "pymobiledevice3.exceptions", SimpleNamespace(
        PyMobileDevice3Exception=Missing, GetProhibitedError=Missing, MissingValueError=Missing,
    ))
    monkeypatch.setitem(sys.modules, "pymobiledevice3.services.diagnostics",
                        SimpleNamespace(DiagnosticsService=lambda _client: Diagnostics()))
    monkeypatch.setattr(verification, "session", connect)
    fields, sources, _ = asyncio.run(verification.collect(PHONE))
    assert fields["RegulatoryModelNumber"] == "A2638"
    assert fields["BatteryCurrentCapacity"] == 15
    assert fields["display"] == "DISPLAY123"
    assert fields["front_camera"] == "CAMERA123"
    assert sources["front_camera"] == "IORegistry: IOService"


def test_legacy_reference_and_private_atomic_json(tmp_path):
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"version": 1, "device_id": PHONE, "parts": {"battery": "BATTERY123"}}))
    reference = verification.load_reference(old, PHONE)
    assert reference["battery"] == "BATTERY123"
    with pytest.raises(transport.BackendError, match="different"):
        verification.load_reference(old, "a" * 40)
    result = verification.make_report(PHONE, {"SerialNumber": "PHONE1234", "battery": "BATTERY123"}, {})
    target = tmp_path / "reference.json"
    verification.save_reference(target, result)
    content = target.read_bytes()
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        verification.save_reference(target, result)
    assert target.read_bytes() == content
    assert verification.load_reference(target, PHONE)["SerialNumber"] == "PHONE1234"


@pytest.mark.parametrize("name", ["/DCIM/../x", "DCIM", "/DCIM/./x", "/DCIM/a\\b", "/DCIM/a\x00b"])
def test_media_path_rejects_escape_and_invalid_names(name):
    with pytest.raises(transport.BackendError):
        files.media_path(name)


@pytest.mark.parametrize("chunk,finished", [(b"test", True), (b"", False)])
def test_afc_download_closes_handle_and_publishes_only_complete_data(monkeypatch, tmp_path, chunk, finished):
    class Afc(FakeClient):
        async def stat(self, path):
            return {"st_ifmt": "S_IFREG", "st_size": 4} if path.endswith(".jpg") else {"st_ifmt": "S_IFDIR"}

        async def fopen(self, path, mode):
            assert path == "/DCIM/photo.jpg" and mode == "r"
            return 7

        async def fread(self, fd, size):
            assert fd == 7 and size == 4
            return chunk

        async def fclose(self, fd):
            assert fd == 7
            self.file_closed = True

    afc = Afc()
    monkeypatch.setitem(sys.modules, "pymobiledevice3.services.afc", SimpleNamespace(AfcService=lambda _client: afc))

    @asynccontextmanager
    async def session(identifier):
        assert identifier == PHONE
        yield FakeClient()

    monkeypatch.setattr(files, "session", session)
    target = tmp_path / "photo.jpg"
    if finished:
        asyncio.run(files.download(PHONE, "/DCIM/photo.jpg", target))
        assert target.read_bytes() == chunk
    else:
        with pytest.raises(transport.BackendError, match="incomplete"):
            asyncio.run(files.download(PHONE, "/DCIM/photo.jpg", target))
        assert not list(tmp_path.iterdir())
    assert afc.closed and afc.file_closed


@pytest.mark.parametrize("action,arguments", [
    (files.delete_file, (PHONE, "/DCIM/photo.jpg")),
    (operations.power, (PHONE, "reboot")),
    (operations.change_apps, (PHONE,)),
])
def test_device_changes_are_gated_before_loading_hardware(action, arguments):
    with pytest.raises(transport.BackendError, match="separate test device"):
        asyncio.run(action(*arguments))


def test_ipsw_manifest_is_read_without_extracting(tmp_path):
    archive = tmp_path / "device.ipsw"
    with ZipFile(archive, "w") as file:
        file.writestr("BuildManifest.plist", plistlib.dumps({
            "ProductVersion": "26.2", "ProductBuildVersion": "23C55",
            "SupportedProductTypes": ["iPhone14,2", "../invalid"],
        }))
    result = firmware.inspect_ipsw(archive)
    assert result["build"] == "23C55"
    assert result["models"] == ["iPhone14,2"]
    assert result["signed"] is None
    assert list(tmp_path.iterdir()) == [archive]


def test_firmware_restore_requires_separate_erase_confirmation():
    with pytest.raises(transport.BackendError, match="Confirm erase separately"):
        asyncio.run(firmware.apply_signed_ipsw(PHONE, "example.ipsw", confirmed=True, erase=True))


def test_firmware_restore_adapter_pins_the_ecid_and_uses_local_ipsw(monkeypatch, tmp_path):
    archive = tmp_path / "device.ipsw"
    with ZipFile(archive, "w") as file:
        file.writestr("BuildManifest.plist", plistlib.dumps({"SupportedProductTypes": ["iPhone14,2"]}))

    async def get_value(*, key):
        return {"ProductType": "iPhone14,2", "UniqueChipID": 12345}[key]

    @asynccontextmanager
    async def connect(identifier):
        assert identifier == PHONE
        yield SimpleNamespace(get_value=get_value)

    async def wait():
        return 0

    async def spawn(*args, **kwargs):
        assert args[1:] == ("-m", "pymobiledevice3", "restore", "update",
                            "--ecid", "0x3039", "--ipsw", str(archive))
        return SimpleNamespace(wait=wait)

    monkeypatch.setattr(firmware, "session", connect)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    asyncio.run(firmware.apply_signed_ipsw(PHONE, archive, confirmed=True))
