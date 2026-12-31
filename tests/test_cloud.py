import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from tele_safe_drive.core import LocalBackend, generate_key, upload_file
from tele_safe_drive.cloud import Stream, Volume
from mock_client import observe_mount, copy_through_callbacks


class CloudTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.data = os.urandom(900000)
        src = root / "test.bin"
        src.write_bytes(self.data)
        channel = LocalBackend(root / "remote")
        key = generate_key()
        self.item = json.loads(upload_file(src, channel, key, 256*1024).to_json())
        self.calls = []
        def fetch(ref):
            self.calls.append(ref)
            return channel.get(ref)
        self.stream = Stream(SimpleNamespace(files={"Videos/test.bin": self.item},
                    channel=SimpleNamespace(get=fetch, put=channel.put), key=key), print)
        self.stream.vault.commit = lambda files: setattr(self.stream.vault, "files", files)

    def test_range(self):
        self.assertEqual(self.calls, [])
        for _ in range(2):
            self.assertEqual(self.stream.read(self.item, 200, 262100), self.data[262100:262300])
        self.assertEqual(len(self.calls), 2)

    def test_win(self):
        callbacks = observe_mount(self)
        letter = next(c + ":" for c in "ZYXWVU" if not os.path.exists(c + ":\\"))
        vol = Volume(self.stream, letter, lambda fn,*a: fn(*a))
        vol.start()
        root = Path(letter + "\\")
        try:
            time.sleep(.6)
            print("Mounted", root, list(root.iterdir()), flush=True)
            f = root / "Videos" / "test.bin"
            self.assertEqual(f.stat().st_size, len(self.data))
            self.assertEqual(f.read_bytes(), self.data)
            dest = root / "New" / "upload.bin"
            data = self.data * 6
            if callbacks:
                callbacks[-1].mkdir("/New", 0o777)
                copy_through_callbacks(callbacks[-1], "/New/upload.bin", data)
            else:
                (root / "New").mkdir()
                dest.write_bytes(data)
            time.sleep(.8)
            self.assertIn("New/upload.bin", self.stream.vault.files)
            self.assertEqual(dest.read_bytes(), data)
        finally:
            vol.close()
        self.assertFalse(root.exists())


if __name__ == "__main__":
    unittest.main()
