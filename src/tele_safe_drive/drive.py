"""Single-writer encrypted channel archive with an Explorer working folder."""
import hashlib
import io
import json
import os
import secrets
import stat
import subprocess
import tempfile
import time
from pathlib import Path, PureWindowsPath

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .core import TelegramBackend, Manifest, upload_file, download_file

MARK = "TeleSafeDrive catalog v1"
MAGIC = b"TSD1"


class Channel(TelegramBackend):
    def __init__(self, client, entity):
        self.client, self.entity = client, entity
        self.identity = str(entity.id)

    def latest(self):
        for m in self.client.iter_messages(self.entity):
            if m.raw_text == MARK and m.document:
                return str(m.id)
        return None

    def publish(self, data):
        buf = io.BytesIO(data)
        buf.name = "catalog.bin"
        return str(self.client.send_file(self.entity, buf, caption=MARK, force_document=True).id)


def check_link(path):
    if getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or path.is_symlink():
        raise ValueError(f"Links and junctions are unsupported. Remove {path} from the drive.")


def safe_path(root, name):
    parts = name.split("/")
    if any(p in ("", ".", "..") or "\\" in p or ":" in p or p.rstrip(" .") != p
           or PureWindowsPath(p).anchor or os.path.isreserved(p) for p in parts):
        raise ValueError("Unsafe catalog path")
    check_link(root)
    for p in parts:
        root = root / p
        if os.path.lexists(root):
            check_link(root)
    return root


def signature(path):
    s = path.stat()
    return (s.st_size, s.st_mtime_ns, s.st_ino)


class Vault:
    def __init__(self, channel, password, root, head):
        self.channel, self.root, self.head = channel, root, head
        self.aad = MAGIC + channel.identity.encode()
        data = channel.get(head) if head else None
        if head and (not data or not data.startswith(MAGIC)):
            raise ValueError("Missing or damaged channel catalog")
        self.salt = data[4:20] if data else secrets.token_bytes(16)
        self.key = hashlib.scrypt(password.encode(), salt=self.salt, n=2**16,
                                  r=8, p=1, maxmem=128*1024**2, dklen=32)
        self.files, self.seen, self.pending = {}, {}, {}
        if data:
            try:
                self.files = json.loads(AESGCM(self.key).decrypt(data[20:32], data[32:], self.aad))
            except InvalidTag:
                raise ValueError("Incorrect drive passphrase or damaged catalog.") from None
        else:
            self.commit({})
        if root is not None:
            root.mkdir(parents=True, exist_ok=True)
            check_link(root)

    def commit(self, files):
        nonce = secrets.token_bytes(12)
        blob = AESGCM(self.key).encrypt(nonce, json.dumps(files).encode(), self.aad)
        if self.channel.latest() != self.head:
            raise RuntimeError("Channel changed on another device. Disconnect and reconnect.")
        self.head = self.channel.publish(MAGIC + self.salt + nonce + blob)
        self.files = files

    def scan(self, report, stopping):
        waiting = 0
        check_link(self.root)
        def fail(error):
            raise error
        for base, dirs, names in os.walk(self.root, onerror=fail):
            for d in dirs:
                check_link(Path(base) / d)
            for name in names:
                if stopping():
                    return
                if name.lower() in ("desktop.ini", "thumbs.db") or name.startswith("~$"):
                    continue
                path = Path(base) / name
                check_link(path)
                rel = path.relative_to(self.root).as_posix()
                sig = signature(path)
                if self.seen.get(rel) == sig:
                    continue
                if self.pending.get(rel) != sig:
                    self.pending[rel] = sig
                    waiting += 1
                    continue
                old = self.files.get(rel)
                if old and old["size"] == sig[0]:
                    report("Checking " + rel)
                    with path.open("rb") as f:
                        same = hashlib.file_digest(f, "sha256").hexdigest() == old["sha256"]
                    if same and signature(path) == sig:
                        self.seen[rel] = sig
                        self.pending.pop(rel, None)
                        continue
                report("Uploading " + rel)
                entry = upload_file(path, self.channel, self.key, 16*1024**2, delay_seconds=0.5)
                if signature(path) != sig:
                    waiting += 1
                    continue
                updated = self.files.copy()
                for previous in self.files:
                    if previous.lower() == rel.lower():
                        del updated[previous]
                updated[rel] = json.loads(entry.to_json())
                self.commit(updated)
                self.seen[rel] = sig
                self.pending.pop(rel, None)
        report(f"{waiting} settling  •  {len(self.files)} archived" if waiting else
               f"Scan complete  •  {len(self.files)} archived")

    def restore(self, rel):
        dest = safe_path(self.root, rel)
        if dest.exists():
            raise FileExistsError("Move the existing local file out of the drive before restoring.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=self.root.parent) as folder:
            temp = Path(folder) / "verified"
            download_file(Manifest.from_json(json.dumps(self.files[rel])), self.channel, self.key, temp)
            safe_path(self.root, rel)
            os.rename(temp, dest)  # Windows refuses to replace an existing destination.
        self.seen[rel] = signature(dest)


class Mapping:
    def __init__(self, letter, root):
        if letter not in [chr(i) + ":" for i in range(68, 91)]:
            raise ValueError("Choose a drive letter D through Z.")
        self.letter, self.root = letter, root
        self.exe = str(Path(os.environ["SystemRoot"]) / "System32" / "subst.exe")

    def run(self, arg):
        subprocess.run([self.exe, self.letter, arg], check=True, capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)

    def mount(self):
        if os.path.exists(self.letter + "\\"):
            if os.path.samefile(self.letter + "\\", self.root):
                return
            raise ValueError(f"{self.letter} is already in use. Choose another letter.")
        self.run(str(self.root))

    def close(self):
        if os.path.exists(self.letter + "\\") and os.path.samefile(self.letter + "\\", self.root):
            self.run("/D")
