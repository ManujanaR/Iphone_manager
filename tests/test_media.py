from pathlib import Path
import shutil
import tempfile
import unittest
import wave

from docklane import media


class MediaTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is unavailable")
    def test_ringtone_conversion_publishes_a_separate_aac_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            audio = root / "source.wav"
            with wave.open(str(audio), "wb") as source:
                source.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
                source.writeframes(b"\0" * 44100)
            original = audio.read_bytes()
            media.make_ringtone(audio, root)
            output, = root.glob("ringtone-*/ringtone.m4r")
            self.assertEqual(output.read_bytes()[4:8], b"ftyp")
            self.assertEqual(audio.read_bytes(), original)
