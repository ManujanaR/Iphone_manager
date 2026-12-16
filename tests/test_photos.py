import base64
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docklane import device, photos


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aGugAAAAASUVORK5CYII="
)


class PhotoTests(unittest.TestCase):
    def test_cached_photo_distinguishes_models_and_prefers_local_image(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CACHE_HOME": folder}):
            cache = photos.photo_directory("iPhone14,2")
            cache.mkdir(parents=True)
            example = cache / "commons.png"
            example.write_bytes(PNG)
            self.assertEqual(photos.cached_photo("iPhone14,2"), (example, photos.MODEL_PHOTOS["iPhone14,2"]))
            self.assertEqual(photos.cached_photo("iPhone14,3"), (None, None))
            local = cache / "local.png"
            local.write_bytes(PNG)
            self.assertEqual(photos.cached_photo("iPhone14,2"), (local, None))

    def test_unknown_model_and_path_traversal_are_rejected(self):
        with self.assertRaisesRegex(device.DeviceError, "model identifier"):
            photos.photo_directory("../iPhone14,2")
        with patch.object(photos, "urlopen") as request:
            with self.assertRaisesRegex(device.DeviceError, "unavailable"):
                photos.download_model_photo("iPhone14,3")
            request.assert_not_called()

    def test_photo_download_uses_exact_static_url(self):
        model = photos.MODEL_PHOTOS["iPhone14,2"]
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, {"XDG_CACHE_HOME": folder}),
            patch.object(photos, "urlopen") as request,
            patch.object(photos, "cache_image") as cache,
        ):
            response = request.return_value.__enter__.return_value
            response.geturl.return_value = model.download
            destination, attribution = photos.download_model_photo("iPhone14,2")
        self.assertEqual(request.call_args.args[0].full_url, model.download)
        self.assertEqual(destination.name, "commons.png")
        self.assertEqual(attribution, model)
        cache.assert_called_once_with(response, destination, None)

    def test_decode_and_cache_a_local_png(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is unavailable")

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "sample.png"
            Image.new("RGB", (12, 8), "#176052").save(source)
            destination = Path(folder) / "cache" / "local.png"
            photos.cache_image(io.BytesIO(source.read_bytes()), destination, None)
            self.assertTrue(destination.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with self.assertRaisesRegex(device.DeviceError, "valid JPEG or PNG"):
                photos.cache_image(io.BytesIO(b"not a photo"), destination, None)
            self.assertTrue(destination.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
