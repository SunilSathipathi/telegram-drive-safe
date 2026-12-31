import ctypes
import io
import os
import tempfile
import threading
import time
import tkinter as tk
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from mock_client import Client, observe_mount, copy_through_callbacks
import hybrid_app as appmod
from tele_safe_drive.hybrid import Hybrid, PART, PREFIX, mobile_name
from tele_safe_drive.drive import Vault, Channel
from tele_safe_drive.incoming import Incoming
from tele_safe_drive.cloud import Stream
from telethon import types


class Phone(Client):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.reads = []

    def __call__(self, req):
        assert req.file_part == len(self.parts)
        assert req.file_total_parts in (-1, req.file_part+1)
        self.parts.append(req.bytes)
        return True

    def iter_messages(self, entity, min_id=0, reverse=False):
        posts = list(self.posts[min_id:])
        return iter(posts if reverse else reversed(posts))

    def send_file(self, entity, buf, caption="", force_document=True, **opts):
        if isinstance(buf, types.InputFileBig):
            assert buf.parts == len(self.parts)
            data = b"".join(self.parts)
            self.parts.clear()
        else:
            data = buf.read()
        msg = SimpleNamespace(id=len(self.posts)+1, raw_text=caption, document=True,
            media=types.MessageMediaDocument(), content=data,
            file=SimpleNamespace(name=buf.name, size=len(data), mime_type=opts.get("mime_type", "text/plain")))
        self.posts.append(msg)
        return msg

    def mobile(self, name, data, caption=""):
        buf = io.BytesIO(data)
        buf.name = name
        return self.send_file(None, buf, caption)

    def iter_download(self, msg, offset, request_size, limit):
        assert request_size == PART and limit == 1
        self.reads.append((msg.id, offset))
        return nullcontext(iter([msg.content[offset:offset + PART]]))


class HybridTest(unittest.TestCase):
    def test_archive_and_media(self):
        client = Phone()
        ch = Channel(client, SimpleNamespace(id=333))
        archive = Vault(ch, "mock passphrase", None, None)
        legacy = Incoming("/old.txt", Stream(archive, print))
        legacy.write(b"private", 0)
        legacy.finish()
        client.mobile("a.txt", b"one", PREFIX + "Private/a.txt")
        client.mobile("a.txt", b"two")
        msg = client.mobile(None, b"photo")
        msg.media = types.MessageMediaPhoto()
        msg.file.mime_type = "image/jpeg"
        msg.file.ext = ".jpg"
        stream = Hybrid(archive, print)
        stream.poll(True)
        self.assertEqual(set(stream.vault.files), {"Private/old.txt","Documents/a.txt",
            "Documents/a (5).txt","Photos/Telegram-6.jpg"})
        self.assertFalse(client.reads)
        self.assertEqual(stream.read(stream.vault.files["Private/old.txt"],7,0), b"private")
        self.assertEqual(stream.read(stream.vault.files["Documents/a.txt"],3,0), b"one")
        self.assertEqual(client.reads, [(4,0)])
        self.assertNotIn("..", mobile_name(client.mobile("../bad", b"a")).split("/"))

    def test_windows(self):
        callbacks = observe_mount(self)
        client = Phone()
        with tempfile.TemporaryDirectory() as temp, patch.object(appmod, "HOME", Path(temp)), \
                patch.object(appmod, "TelegramClient", return_value=client), \
                patch.object(appmod.simpledialog, "askstring", return_value="test phrase for mock only"), \
                patch.object(appmod.messagebox, "showerror") as errors:
            letter = next(c + ":" for c in "ZYXWVU" if not os.path.exists(c + ":\\"))
            root = Path(letter + "\\")
            src = Path(temp) / "input.bin"
            src.write_bytes(os.urandom(22*PART))
            dest = root / "Videos" / "example.mp4"
            secret = root / "Private" / "secret.txt"
            mobile = root / "Documents" / "phone.txt"
            for first in [True, False]:
                window = tk.Tk()
                window.withdraw()
                app = appmod.App(window)
                results = []
                def exercise():
                    try:
                        time.sleep(.8)
                        if first:
                            if callbacks:
                                copy_through_callbacks(callbacks[-1], "/Videos/example.mp4", src.read_bytes())
                                copy_through_callbacks(callbacks[-1], "/Private/secret.txt", b"private payload")
                                copy_through_callbacks(callbacks[-1], "/hello.txt", b"hello")
                            else:
                                self.assertTrue(ctypes.windll.kernel32.CopyFileW(str(src), str(dest), True))
                                secret.write_bytes(b"private payload")
                                (root / "hello.txt").write_bytes(b"hello")
                            time.sleep(.8)
                            self.assertEqual(len(client.posts), 5)
                            self.assertEqual(client.posts[1].content, src.read_bytes())
                            self.assertEqual(client.posts[4].content, b"hello")
                            for msg in client.posts:
                                self.assertNotIn("secret.txt", msg.raw_text)
                                self.assertNotIn(b"private payload", msg.content)
                            client.mobile("phone.txt", b"from phone")
                            for _ in range(170):
                                if mobile.exists():
                                    break
                                time.sleep(.1)
                        self.assertEqual(mobile.read_bytes(), b"from phone")
                        self.assertEqual(secret.read_bytes(), b"private payload")
                        self.assertEqual(dest.read_bytes(), src.read_bytes())
                        self.assertEqual((root/"hello.txt").read_bytes(), b"hello")
                        results.append("ok")
                    except BaseException as e:
                        results.append(repr(e))
                    finally:
                        window.after(0, app.close)
                def tick():
                    if not app.busy or errors.called:
                        app.close()
                    elif hasattr(app, "listing"):
                        threading.Thread(target=exercise, daemon=True).start()
                    else:
                        window.after(100, tick)
                app.busy = True
                app.commands = appmod.queue.Queue()
                app.commands.put(0)
                threading.Thread(target=app.worker, args=(1,"x"*32,letter), daemon=True).start()
                window.after(100,tick)
                window.after(30000,app.close)
                window.mainloop()
                errors.assert_not_called()
                self.assertEqual(results, ["ok"])
                self.assertFalse(root.exists())
                self.assertFalse((Path(temp)/"111").exists())
