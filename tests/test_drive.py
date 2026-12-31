import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tele_safe_drive.drive import Mapping, Vault, safe_path
from tele_safe_drive.core import LocalBackend


class Fake(LocalBackend):
    identity = "123"
    head = None

    def latest(self):
        return self.head

    def publish(self, data):
        self.head = self.put(os.urandom(8).hex(), data)
        return self.head


class DriveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base / "files"
        self.folder.mkdir()
        self.channel = Fake(self.base / "messages")

    def test_archive(self):
        v = Vault(self.channel, "test", self.folder, None)
        p = self.folder / "folder" / "private.txt"
        p.parent.mkdir()
        for content in [b"hello", b"world!", b""]:
            p.write_bytes(content)
            for _ in range(2):
                v.scan(print, lambda: False)
            head = self.channel.latest()
            self.assertNotIn(b"private", self.channel.get(head))
            with self.assertRaises(FileExistsError):
                v.restore("folder/private.txt")
            p.unlink()
            v = Vault(self.channel, "test", self.folder, head)
            v.restore("folder/private.txt")
            self.assertEqual(content, p.read_bytes())
        with self.assertRaises(ValueError):
            Vault(self.channel, "wrong", self.folder, head)
        self.channel.head = None
        with self.assertRaises(RuntimeError):
            v.commit({})

    def test_paths(self):
        for path in ("../escape", "c:/outside", "CON", "a:b", "x\\..\\x", "/abs"):
            with self.assertRaises(ValueError):
                safe_path(self.folder, path)

    def test_mapping(self):
        letter = next(c + ":" for c in "ZYXWVUT" if not os.path.exists(c + ":\\"))
        m = Mapping(letter, self.folder)
        m.mount()
        try:
            (Path(letter + "\\") / "probe").write_text("ok")
            self.assertEqual((self.folder / "probe").read_text(), "ok")
        finally:
            m.close()
        self.assertFalse(os.path.exists(letter + "\\"))
