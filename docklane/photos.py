"""Model-specific photos cached locally after an explicit request."""

from dataclasses import dataclass
from gettext import gettext as _
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

from . import device


@dataclass(frozen=True)
class ModelPhoto:
    model: str
    filename: str
    path: str
    author: str
    license: str

    @property
    def source(self):
        return "https://commons.wikimedia.org/wiki/File:" + self.filename

    @property
    def download(self):
        return "https://upload.wikimedia.org/wikipedia/commons/" + self.path


IPHONE_X = ModelPhoto("iPhone X", "Apple_iPhone_X_-_front_(8121).jpg",
                      "8/89/Apple_iPhone_X_-_front_%288121%29.jpg", "Gregory Varnum", "CC BY-SA 4.0")
MODEL_PHOTOS = {
    "iPhone10,3": IPHONE_X,
    "iPhone10,6": IPHONE_X,
    "iPhone13,2": ModelPhoto("iPhone 12", "IPhone_12_Black_256g.jpg",
                            "c/cf/IPhone_12_Black_256g.jpg", "茅野ふたば", "CC BY-SA 4.0"),
    "iPhone14,2": ModelPhoto("iPhone 13 Pro", "Apple_iPhone_13_Pro.jpg",
                            "b/ba/Apple_iPhone_13_Pro.jpg", "SimonWaldherr", "CC BY-SA 4.0"),
    "iPhone18,3": ModelPhoto("iPhone 17", "Mist_Blue_iPhone_17_(cropped).jpg",
                            "f/f6/Mist_Blue_iPhone_17_%28cropped%29.jpg", "Ahmad Ali Karim", "CC0 1.0"),
}
MAX_BYTES = 8 * 1024 * 1024


def photo_directory(product_type):
    if not isinstance(product_type, str) or not re.fullmatch(r"(iPhone|iPad|iPod)[0-9]{1,3},[0-9]{1,3}", product_type):
        raise device.DeviceError(_("The connected device did not provide a usable model identifier."))
    root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return root / "docklane" / "models" / product_type


def cached_photo(product_type):
    try:
        folder = photo_directory(product_type)
    except device.DeviceError:
        return None, None
    personal = folder / "local.png"
    if personal.is_file():
        return personal, None
    example = folder / "commons.png"
    if example.is_file() and product_type in MODEL_PHOTOS:
        return example, MODEL_PHOTOS[product_type]
    return None, None


def cache_image(stream, destination, cancel):
    from PIL import Image, ImageOps

    device.check_cancelled(cancel)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as directory:
        source = Path(directory) / "source"
        preview = Path(directory) / "preview.png"
        size = 0
        deadline = time.monotonic() + 25
        with source.open("wb") as output:
            while block := stream.read(64 * 1024):
                device.check_cancelled(cancel)
                if time.monotonic() > deadline:
                    raise device.DeviceError(_("Loading the model photo timed out."))
                size += len(block)
                if size > MAX_BYTES:
                    raise device.DeviceError(_("The model photo exceeds the 8 MB limit."))
                output.write(block)
        try:
            with Image.open(source, formats=["JPEG", "PNG"]) as original:
                width, height = original.size
                if not (0 < width <= 7000 and 0 < height <= 7000 and width * height <= 30_000_000):
                    raise device.DeviceError(_("The model photo exceeds the supported image dimensions."))
                image = ImageOps.exif_transpose(original)
                image.thumbnail((500, 500))
                image.convert("RGB").save(preview, format="PNG")
        except (OSError, Image.DecompressionBombError) as error:
            raise device.DeviceError(_("Choose a valid JPEG or PNG model photo.")) from error
        device.check_cancelled(cancel)
        preview.replace(destination)


def download_model_photo(product_type, cancel=None):
    photo = MODEL_PHOTOS.get(product_type)
    if photo is None:
        raise device.DeviceError(_("A source photo is unavailable for this model. Choose a local photo."))
    destination = photo_directory(product_type) / "commons.png"
    request = Request(photo.download, headers={
        "User-Agent": "Docklane/0.1 (+https://github.com/ManujanaR/Iphone_manager)",
    })
    try:
        device.check_cancelled(cancel)
        with urlopen(request, timeout=8) as response:
            if response.geturl() != photo.download:
                raise device.DeviceError(_("The photo source returned an unexpected redirect."))
            cache_image(response, destination, cancel)
    except (URLError, TimeoutError) as error:
        raise device.DeviceError(_("Could not reach Wikimedia Commons. Choose a local photo or try again.")) from error
    return destination, photo


def save_local_photo(product_type, source, cancel=None):
    path = Path(source)
    if not path.is_file():
        raise device.DeviceError(_("Choose a local JPEG or PNG model photo."))
    destination = photo_directory(product_type) / "local.png"
    with path.open("rb") as stream:
        cache_image(stream, destination, cancel)
    return destination, None
