"""Sequential new-file uploads with a bounded RAM buffer."""
import base64
import hashlib
import os
import uuid
from dataclasses import asdict
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .core import ChunkRef, Manifest


class Incoming:
    size = 4*1024**2

    def __init__(self, name, stream):
        self.name, self.stream = name, stream
        self.buf = bytearray()
        self.sha = hashlib.sha256()
        self.manifest = Manifest(1, uuid.uuid4().hex, name.split("/")[-1], 0, "", self.size, [])
        self.expected = 0
        self.failed = False

    def push(self):
        m = self.manifest
        idx = len(m.chunks)
        nonce = os.urandom(12)
        blob = uuid.uuid4().hex + ".bin"
        cipher = AESGCM(self.stream.vault.key).encrypt(nonce, bytes(self.buf), f"{m.file_id}:{idx}".encode())
        self.stream.report(f"Uploading {m.original_name}  •  part {idx+1}")
        ref = self.stream.vault.channel.put(blob, cipher)
        m.chunks.append(ChunkRef(idx, blob, base64.b64encode(nonce).decode(), len(self.buf),
                                 len(cipher), hashlib.sha256(self.buf).hexdigest(), ref))
        self.buf.clear()

    def write(self, data, offset):
        if self.failed or offset != self.manifest.size:
            raise ValueError("Only sequential copies to new files are supported")
        self.sha.update(data)
        self.manifest.size += len(data)
        view = memoryview(data)
        while view:
            n = min(len(view), self.size-len(self.buf))
            self.buf.extend(view[:n])
            view = view[n:]
            if len(self.buf) == self.size:
                self.push()
        return len(data)

    def finish(self):
        m = self.manifest
        if self.failed or m.size < self.expected:
            raise ValueError("Incomplete upload. Keep the original and retry.")
        if self.buf or not m.chunks:
            self.push()
        m.sha256 = self.sha.hexdigest()
        vault = self.stream.vault
        vault.commit({**vault.files, self.name.lstrip("/"): asdict(m)})
        self.stream.refresh()
        self.stream.report(f"Archived  •  {self.name}")
