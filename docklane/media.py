"""Local media conversions."""

from gettext import gettext as _
from pathlib import Path

from . import device


def make_ringtone(source, destination, cancel=None):
    audio = Path(source).resolve(strict=True)
    if not audio.is_file():
        raise device.DeviceError(_("Choose a local audio file."))

    def convert(staging):
        output = staging / "ringtone.m4r"
        device.run_tool([
            "ffmpeg", "-nostdin", "-v", "error", "-n", "-protocol_whitelist", "file,pipe",
            "-i", str(audio), "-map", "0:a:0", "-vn", "-t", "30",
            "-c:a", "aac", "-f", "ipod", str(output),
        ], cancel=cancel, timeout=None)
        with output.open("rb") as ringtone:
            if ringtone.read(8)[4:] != b"ftyp":
                raise device.DeviceError(_("The converter did not produce a valid ringtone file."))

    return device.publish_directory(destination, "ringtone", convert, cancel)
