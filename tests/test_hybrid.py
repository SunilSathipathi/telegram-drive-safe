import asyncio
import ctypes
import io
import os
import struct
import subprocess
import zlib
import tempfile
import threading
import time
import tkinter as tk
import unittest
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
from telethon.sync import TelegramClient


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

    @property
    def loop(self):
        return asyncio.get_event_loop()

    def iter_download(self, msg, offset, request_size, limit):
        # Run Telethon's real iterator, replacing only the network request.
        client = TelegramClient(None, 1, "offline")
        async def request(sender, req):
            self.reads.append((msg.id, req.offset))
            return SimpleNamespace(bytes=msg.content[req.offset:req.offset + req.limit])
        client._call = request
        if isinstance(msg.media, types.MessageMediaPhoto):
            media = types.MessageMediaPhoto(photo=types.Photo(
                msg.id, 1, b"ref", None, [types.PhotoSize("x", 100, 100, len(msg.content))], 0))
        else:
            media = types.MessageMediaDocument(document=types.Document(
                msg.id, 1, b"ref", None, msg.file.mime_type, len(msg.content), 0, []))
        message = types.Message(msg.id, types.PeerChannel(333), media=media)
        return client.iter_download(message, offset=offset, request_size=request_size, limit=limit)


class HybridTest(unittest.TestCase):
    def test_archive_and_media(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.addCleanup(asyncio.set_event_loop, None)
        self.addCleanup(loop.close)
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
        self.assertEqual(stream.read(stream.vault.files["Photos/Telegram-6.jpg"], 5, 0), b"photo")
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
            image = root / "Photos" / "sample.png"
            def chunk(tag, data):
                return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag+data))
            pixels = b"".join(b"\0" + os.urandom(1500) for _ in range(368))
            png = (b"\x89PNG\r\n\x1a\n" +
                   chunk(b"IHDR", struct.pack(">IIBBBBB", 500, 368, 8, 2, 0, 0, 0)) +
                   chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))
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
                            photo = client.mobile("sample.png", png)
                            photo.file.mime_type = "image/png"
                            for _ in range(170):
                                if mobile.exists():
                                    break
                                time.sleep(.1)
                        self.assertEqual(mobile.read_bytes(), b"from phone")
                        # A separate viewer process must be able to decode the PNG on the drive.
                        subprocess.run([sys.executable, "-c",
                            "import sys, tkinter as tk; root=tk.Tk(); root.withdraw(); "
                            "pic=tk.PhotoImage(file=sys.argv[1]); "
                            "assert (pic.width(), pic.height()) == (500,368); root.destroy()",
                            str(image)], check=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
                        for source, expected in [(image, png), (mobile, b"from phone")]:
                            with source.open("rb") as opened:
                                self.assertEqual(opened.read(16), expected[:16])
                            target = Path(temp) / source.name
                            if not ctypes.windll.kernel32.CopyFileW(str(source), str(target), False):
                                raise ctypes.WinError()
                            self.assertEqual(target.read_bytes(), expected)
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
                window.after(60000,app.close)
                window.mainloop()
                errors.assert_not_called()
                self.assertEqual(results, ["ok"])
                self.assertFalse(root.exists())
                self.assertFalse((Path(temp)/"111").exists())
