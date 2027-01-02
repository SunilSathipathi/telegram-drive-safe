"""Hybrid volume. Private content always uses the encrypted archive protocol."""
import io
import mimetypes
import os
import re
import secrets
import time
from types import SimpleNamespace

from telethon import functions, types
from telethon.errors import FileReferenceExpiredError, FilerefUpgradeNeededError
from .cloud import Stream
from .drive import MARK
from .incoming import Incoming

PART = 512 * 1024
SMALL = 10 * 1024**2
MAX_NATIVE = 4000 * PART
PREFIX = "TeleSafeDrive • /"
FOLDERS = ("Private", "Photos", "Videos", "Music", "Documents")
BAD = re.compile(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]')


async def download_part(client, msg, offset):
    # Telethon 1.46 initializes its internal client lazily on first iteration.
    # Its synchronous context manager looks up that client before it exists.
    async with client.iter_download(msg, offset=offset, request_size=PART, limit=1) as chunks:
        async for chunk in chunks:
            return bytes(chunk)
    raise IOError("Telegram returned no data for this part")


def private(path):
    return path.strip("/").split("/", 1)[0].casefold() == "private"


def clean(name):
    value = BAD.sub("_", name).strip(" .") or "attachment"
    if os.path.isreserved(value):
        value = "_" + value
    if value.casefold() in ("desktop.ini", "autorun.inf", "thumbs.db") or value.lower().endswith((".lnk", ".url", ".scf")):
        value += ".download"
    if len(value.encode("utf-16-le")) > 480:
        base, ext = os.path.splitext(value)
        value = base[:100] + ext[:16]
    return value


def mobile_name(msg):
    if not isinstance(msg.media, (types.MessageMediaPhoto, types.MessageMediaDocument)):
        return
    f = msg.file
    if not f or not f.size:
        return
    caption = msg.raw_text or ""
    if caption == MARK or (caption == f.name and re.fullmatch(r"[a-f0-9]{32}\.bin", caption)):
        return
    if caption.startswith(PREFIX):
        path = caption[len(PREFIX):]
        parts = path.split("/")
        if (not private(path) and parts[-1] == f.name and len(path) <= 900
                and all(p and clean(p) == p for p in parts)
                and (len(parts) > 1 or path.casefold() not in {s.casefold() for s in FOLDERS})):
            return path
    mime = f.mime_type or ""
    kind = {"audio": "Music", "video": "Videos", "image": "Photos"}.get(mime.partition("/")[0], "Documents")
    name = f.name or f"Telegram-{msg.id}{f.ext or '.bin'}"
    return kind + "/" + clean(name)


class ArchiveView:
    """Expose old encrypted paths below Private without rewriting the old catalog."""
    def __init__(self, archive):
        self.archive = archive
        self.channel, self.key = archive.channel, archive.key
        self.native = {}

    @property
    def files(self):
        return {**{"Private/" + k: v for k, v in self.archive.files.items()}, **self.native}

    def commit(self, files):
        entries = {path.split("/", 1)[1]: item for path, item in files.items() if private(path)}
        self.archive.commit(entries)


class NativeUpload:
    """One Telegram document per file. Buffer small uploads, stream big uploads."""
    def __init__(self, name, stream):
        self.name, self.stream = name, stream
        self.filename = name.rsplit("/", 1)[1]
        self.manifest = SimpleNamespace(size=0)
        self.expected = 0
        self.failed = False
        self.buf = bytearray()
        self.channel = stream.vault.channel
        self.ident = secrets.randbits(63)
        self.parts = 0

    def send(self, final=False):
        n = self.parts
        data = bytes(self.buf[:PART])
        if not self.channel.client(functions.upload.SaveBigFilePartRequest(
                self.ident, n, n+1 if final else -1, data)):
            raise IOError("Telegram refused an upload part")
        del self.buf[:PART]
        self.parts += 1
        if not n % 8:
            self.stream.report(f"Sending {self.filename}  •  {self.parts/2:g} MiB")

    def write(self, data, offset):
        if self.failed or offset != self.manifest.size:
            raise ValueError("Use a sequential copy with a new filename")
        if max(self.expected, offset + len(data)) > MAX_NATIVE:
            raise ValueError("Ordinary Telegram files must fit in 2,000 MiB. Use Private for larger files.")
        self.manifest.size += len(data)
        self.buf.extend(data)
        if self.manifest.size > SMALL:
            # Retain the final part so its actual count is known even at exact multiples.
            while len(self.buf) > PART:
                self.send()
        return len(data)

    def finish(self):
        if self.failed or self.manifest.size < self.expected or not self.manifest.size:
            raise ValueError("Incomplete or empty attachment. Keep the original and retry.")
        self.stream.report("Posting to Telegram • " + self.filename)
        if self.parts:
            self.send(final=True)
            source = types.InputFileBig(self.ident, self.parts, self.filename)
        else:
            source = io.BytesIO(self.buf)
            source.name = self.filename
        media = self.channel.client.send_file(
            self.channel.entity, source, caption=PREFIX + self.name.lstrip("/"), parse_mode=None,
            mime_type=mimetypes.guess_type(self.filename)[0] or "application/octet-stream",
            attributes=[types.DocumentAttributeFilename(self.filename)], force_document=True)
        if not media or not media.file or media.file.size != self.manifest.size:
            raise IOError("Could not confirm the posted file size. Check Telegram.")
        self.stream.add(media, self.name.lstrip("/"))
        self.stream.refresh()
        self.stream.report("Posted to Telegram • " + self.name)


class Hybrid(Stream):
    def __init__(self, archive, report):
        self.cursor = self.version = 0
        self.ids = set()
        self.paths = {}
        self.folders = {s.casefold() for s in FOLDERS}
        self.next_poll = 0
        self.sync_error = ""
        super().__init__(ArchiveView(archive), report)

    @staticmethod
    def incoming(name, stream):
        if private(name):
            return Incoming(name, stream)
        if len(name) > 900 or any(clean(p) != p for p in name.strip("/").split("/")):
            raise OSError(22, "Unsupported Telegram path")
        return NativeUpload(name, stream)

    def refresh(self):
        super().refresh()
        for folder in FOLDERS:
            self.nodes["/" + folder.casefold()] = ("/" + folder, None)
        self.version += 1

    def add(self, msg, path=None):
        if msg.id in self.ids:
            return False
        path = path or mobile_name(msg)
        if not path or private(path):
            return False
        parents = path.split("/")[:-1]
        dirs = ["/".join(parents[:i+1]).casefold() for i in range(len(parents))]
        if any(d in self.paths for d in dirs):
            path = "Documents/" + clean(path.rsplit("/", 1)[1])
            dirs = ["documents"]
        self.folders.update(dirs)
        stem, ext = os.path.splitext(path)
        suffix = 0
        while path.casefold() in self.paths or path.casefold() in self.folders:
            suffix += 1
            path = f"{stem} ({msg.id}{'-'+str(suffix) if suffix > 1 else ''}){ext}"
        self.paths[path.casefold()] = msg.id
        self.ids.add(msg.id)
        self.vault.native[path] = dict(message=msg, size=msg.file.size, chunk_size=PART,
                                      chunks=None, original_name=path.rsplit("/", 1)[-1])
        return True

    def poll(self, initial=False):
        if not initial and time.monotonic() < self.next_poll:
            return
        channel = self.vault.channel
        changed = False
        try:
            for msg in channel.client.iter_messages(channel.entity, min_id=self.cursor, reverse=True):
                if self.add(msg):
                    changed = True
                self.cursor = max(self.cursor, msg.id)
            self.sync_error = ""
            self.next_poll = time.monotonic() + 12
        except Exception as exc:
            if initial:
                raise
            wait = max(30, getattr(exc, "seconds", 0) + 1)
            self.next_poll = time.monotonic() + wait
            self.sync_error = f"Mobile sync paused for {wait}s • {exc}"
        finally:
            if changed:
                self.refresh()

    def block(self, item, index):
        if "message" not in item:
            return super().block(item, index)
        msg = item["message"]
        key = ("native", msg.id, index)
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        client = self.vault.channel.client
        offset = index * PART
        for attempt in range(2):
            try:
                data = client.loop.run_until_complete(download_part(client, msg, offset))
                break
            except (FileReferenceExpiredError, FilerefUpgradeNeededError):
                if attempt:
                    raise
                fresh = client.get_messages(self.vault.channel.entity, ids=msg.id)
                if not fresh or fresh.file.media.id != msg.file.media.id:
                    raise IOError("File changed or removed. Remount the drive.")
                item["message"] = msg = fresh
        if len(data) != min(PART, item["size"] - offset):
            raise IOError("Incomplete Telegram download")
        self.cache[key] = data
        while len(self.cache) > 64 or sum(map(len, self.cache.values())) > 32*1024**2:
            self.cache.popitem(last=False)
        return data
