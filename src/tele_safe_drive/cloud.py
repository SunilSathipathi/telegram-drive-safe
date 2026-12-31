"""WinFsp volume. Only the encrypted catalog is read during mount."""
import base64
import ctypes
import errno
import hashlib
import os
import stat
import threading
import time
import winreg
from collections import OrderedDict
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .incoming import Incoming


def driver():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WinFsp", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_32KEY) as h:
            dll = Path(winreg.QueryValueEx(h, "InstallDir")[0]) / "bin" / "winfsp-x64.dll"
        if not dll.is_file():
            raise FileNotFoundError()
    except OSError:
        raise RuntimeError("Install WinFsp from https://winfsp.dev/rel/ and reopen TeleSafeDrive.") from None
    os.environ["FUSE_LIBRARY_PATH"] = str(dll)
    from refuse import high
    return high


class Stream:
    incoming = Incoming

    def __init__(self, vault, report):
        self.vault = vault
        self.report = report
        self.cache = OrderedDict()
        self.refresh()

    def refresh(self):
        nodes = {"/": ("/", None)}
        for rel, item in self.vault.files.items():
            path = ""
            parts = rel.split("/")
            for part in parts:
                if part in ("", ".", "..") or os.path.isreserved(part) or "\\" in part or ":" in part:
                    raise ValueError("Invalid path in channel catalog")
                path += "/" + part
                nodes.setdefault(path.casefold(), (path, None))
            if nodes[path.casefold()][1] is not None:
                raise ValueError("Two catalog names differ only by case")
            nodes[path.casefold()] = (path, item)
        for name in nodes:
            parent = name.rpartition("/")[0] or "/"
            if nodes[parent][1] is not None:
                raise ValueError("Archive contains a file and directory with the same name")
        self.nodes = nodes

    def block(self, item, index):
        c = item["chunks"][index]
        key = (item["file_id"], index, c["backend_ref"])
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        self.report(f"Reading {item['original_name']}  •  part {index+1} of {len(item['chunks'])}")
        raw = self.vault.channel.get(c["backend_ref"])
        if not raw or len(raw) != c["cipher_size"] or index != c["index"]:
            raise ValueError("Missing or invalid Telegram chunk")
        plain = AESGCM(self.vault.key).decrypt(base64.b64decode(c["nonce_b64"]), raw,
                                                f"{item['file_id']}:{index}".encode())
        if len(plain) != c["plain_size"] or hashlib.sha256(plain).hexdigest() != c["sha256_plain"]:
            raise ValueError("Chunk integrity check failed")
        if len(plain) <= 32*1024**2:
            self.cache[key] = plain
            while sum(map(len, self.cache.values())) > 32*1024**2 or len(self.cache) > 32:
                self.cache.popitem(last=False)
        self.report("Connected  •  on-demand reads")
        return plain

    def read(self, item, size, offset):
        end = min(offset + size, item["size"])
        data = bytearray()
        while offset < end:
            index, start = divmod(offset, item["chunk_size"])
            chunk = self.block(item, index)
            count = min(end-offset, len(chunk)-start)
            if count <= 0:
                raise ValueError("Invalid chunk length")
            data.extend(chunk[start:start+count])
            offset += count
        return bytes(data)


class Volume:
    def __init__(self, stream, letter, call):
        self.stream, self.letter, self.call = stream, letter, call
        self.api = driver()
        self.ready = threading.Event()
        self.error = None
        self.ptr = None
        self.stamp = time.time()
        self.pending = {}
        self.folders = {}
        self.serial = 0
        self.failure = ""

    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()
        if not self.ready.wait(15) or self.error or not self.ptr:
            raise RuntimeError(f"WinFsp mount failed. Check {self.letter} is free. {self.error or ''}")

    def run(self):
        api, owner, stream = self.api, self, self.stream
        class Ops(api.Operations):
            def init(self, path):
                owner.ptr = api._libfuse.fuse_get_context().contents.fuse
                owner.ready.set()

            def destroy(self, path):
                owner.ptr = None

            def node(self, path):
                for incoming in owner.pending.values():
                    if incoming.name.casefold() == path.casefold():
                        return incoming.name, {"size": max(incoming.expected, incoming.manifest.size)}
                if path.casefold() in owner.folders:
                    return owner.folders[path.casefold()], None
                try:
                    return stream.nodes[path.casefold()]
                except KeyError:
                    raise api.FuseOSError(errno.ENOENT)

            def getattr(self, path, fh=None):
                name, item = self.node(path)
                directory = item is None
                return dict(st_mode=(stat.S_IFDIR | 0o777) if directory else (stat.S_IFREG | 0o666),
                            st_size=0 if directory else item["size"], st_nlink=2 if directory else 1,
                            st_ctime=owner.stamp, st_atime=owner.stamp, st_mtime=owner.stamp,
                            st_uid=0, st_gid=0)

            def readdir(self, path, fh):
                self.node(path)
                names = {key: pair[0] for key, pair in stream.nodes.items()}
                names.update(owner.folders)
                names.update({obj.name.casefold():obj.name for obj in owner.pending.values()})
                return [".", ".."] + [name.rsplit("/", 1)[1] for name in names.values()
                    if name != "/" and (name.rpartition("/")[0] or "/").casefold() == path.casefold()]

            def open(self, path, flags):
                self.node(path)
                return 0

            def validate(self, path):
                parts = path.strip("/").split("/")
                if any(os.path.isreserved(p) or p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
                    raise api.FuseOSError(errno.EINVAL)
                if parts[0].lower() in ("$recycle.bin", "system volume information", "recycler") or parts[-1].lower() in ("desktop.ini", "thumbs.db") or parts[-1].startswith("~$"):
                    raise api.FuseOSError(errno.EACCES)
                try:
                    self.node(path)
                except api.FuseOSError:
                    return
                raise api.FuseOSError(errno.EEXIST)

            def mkdir(self, path, mode):
                self.validate(path)
                owner.folders[path.casefold()] = path
                return 0

            def create(self, path, mode, fi=None):
                self.validate(path)
                if len(owner.pending) >= 4:
                    raise api.FuseOSError(errno.EBUSY)
                owner.serial += 1
                owner.pending[owner.serial] = stream.incoming(path, stream)
                return owner.serial

            def truncate(self, path, length, fh=None):
                for obj in owner.pending.values():
                    if obj.name.casefold() == path.casefold() and length >= obj.manifest.size:
                        obj.expected = length
                        return 0
                raise api.FuseOSError(errno.EACCES)

            def transact(self, obj, fn, *args):
                try:
                    return owner.call(fn, *args)
                except Exception as e:
                    obj.failed = True
                    owner.failure = f"Upload failed • {obj.name} • {e or type(e).__name__}"
                    stream.report(owner.failure)
                    raise api.FuseOSError(errno.EIO)

            def write(self, path, data, offset, fh):
                if fh not in owner.pending:
                    raise api.FuseOSError(errno.EACCES)
                obj = owner.pending[fh]
                return self.transact(obj, obj.write, data, offset)

            def release(self, path, fh):
                obj = owner.pending.get(fh)
                if obj:
                    try:
                        self.transact(obj, obj.finish)
                    finally:
                        owner.pending.pop(fh, None)
                return 0

            def unlink(self, path):
                for obj in owner.pending.values():
                    if obj.name.casefold() == path.casefold():
                        obj.failed = True
                        return 0
                raise api.FuseOSError(errno.EACCES)

            def chmod(self, path, mode):
                return 0

            def read(self, path, size, offset, fh):
                item = self.node(path)[1]
                if not item or "chunks" not in item:
                    raise api.FuseOSError(errno.EBUSY)
                try:
                    return owner.call(stream.read, item, size, offset)
                except Exception as exc:
                    stream.report(f"Read failed • {exc or type(exc).__name__}")
                    raise api.FuseOSError(errno.EIO)

            def statfs(self, path):
                blocks = sum((i["size"] + 4095)//4096 for _, i in stream.nodes.values() if i)
                total = max(2**28, blocks + 2**26)
                return dict(f_bsize=4096, f_frsize=4096, f_blocks=total,
                            f_bfree=total-blocks, f_bavail=total-blocks, f_namemax=255)
        try:
            api.FUSE(Ops(), self.letter, foreground=True, nothreads=True, volname="TeleSafeDrive",
                     fsname="Telegram", **{"FileInfoTimeout": 1000, "CaseInsensitive": True})
        except Exception as exc:
            self.error = exc
        finally:
            self.ready.set()

    def close(self):
        if self.ptr:
            self.api._libfuse.fuse_exit(ctypes.c_void_p(self.ptr))
        self.thread.join(10)
        if self.thread.is_alive():
            raise RuntimeError("WinFsp did not unmount. Close applications using the drive.")
        self.stream.cache.clear()
