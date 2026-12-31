import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tele_safe_drive.core import (LocalBackend, download_file, generate_key,
                                  upload_file)


class RoundTripTest(unittest.TestCase):
    def test_chunked_encrypted_roundtrip_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "wedding-video.mp4"
            src.write_bytes(os.urandom(250_000))
            backend = LocalBackend(root / "channel")
            key = generate_key()

            manifest = upload_file(src, backend, key, chunk_size=64 * 1024)
            self.assertGreater(len(manifest.chunks), 1)
            # No original filename or plaintext in uploaded blobs
            for chunk in manifest.chunks:
                blob = Path(chunk.backend_ref).read_bytes()
                self.assertNotIn(b"wedding", blob)
                self.assertTrue(chunk.blob_id.endswith(".bin"))

            out = root / "restored.mp4"
            download_file(manifest, backend, key, out)
            self.assertEqual(out.read_bytes(), src.read_bytes())

            # Tamper one blob: download must fail, not silently corrupt
            victim = Path(manifest.chunks[0].backend_ref)
            data = bytearray(victim.read_bytes())
            data[0] ^= 0xFF
            victim.write_bytes(bytes(data))
            with self.assertRaises(Exception):
                download_file(manifest, backend, key, root / "bad.mp4")


if __name__ == "__main__":
    unittest.main()
