"""Core: client-side encryption, chunking, manifest, local/Telegram backends.

Security model:
- Files are split into chunks and encrypted locally with AES-256-GCM before upload.
- Chunk names are random; original filenames live only in the local manifest.
- Telegram credentials/session are never stored in this repo. Use env vars and a
  session file outside the project, ideally with a separate Telegram account.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError as exc:  # pragma: no cover
    raise SystemExit("Install dependencies first: pip install -e .") from exc

DEFAULT_CHUNK_SIZE = 512 * 1024 * 1024  # below Telegram free 2 GB per-file limit


def generate_key() -> bytes:
    return AESGCM.generate_key(bit_length=256)


def save_key(path: Path, key: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(base64.b64encode(key).decode())
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_key(path: Path) -> bytes:
    key = base64.b64decode(path.read_text().strip())
    if len(key) != 32:
        raise ValueError("Key must be 32 bytes (AES-256)")
    return key


@dataclass
class ChunkRef:
    index: int
    blob_id: str          # random name, no filename leak
    nonce_b64: str
    plain_size: int
    cipher_size: int
    sha256_plain: str
    backend_ref: str = ""  # local path or Telegram message id


@dataclass
class Manifest:
    version: int
    file_id: str
    original_name: str
    size: int
    sha256: str
    chunk_size: int
    chunks: list[ChunkRef]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Manifest":
        d = json.loads(text)
        d["chunks"] = [ChunkRef(**c) for c in d["chunks"]]
        return cls(**d)


class Backend(Protocol):
    def put(self, blob_id: str, data: bytes) -> str: ...
    def get(self, ref: str) -> bytes: ...


class LocalBackend:
    """Simulates a private Telegram channel with a local folder (for tests/dev)."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)

    def put(self, blob_id: str, data: bytes) -> str:
        path = self.folder / blob_id
        path.write_bytes(data)
        return str(path)

    def get(self, ref: str) -> bytes:
        return Path(ref).read_bytes()


class TelegramBackend:
    """Uploads encrypted blobs to a private Telegram channel via Telethon.

    Requires: pip install telethon, env TG_API_ID / TG_API_HASH, and a session
    file outside the repo. Login/QR/2FA is handled by Telethon on first run.
    Never commit the session file or api_hash.
    """

    def __init__(self, channel: str, session_path: Path):
        try:
            from telethon.sync import TelegramClient
        except ImportError as exc:
            raise SystemExit("Install Telethon: pip install telethon") from exc
        api_id = os.environ.get("TG_API_ID")
        api_hash = os.environ.get("TG_API_HASH")
        if not api_id or not api_hash:
            raise SystemExit("Set TG_API_ID and TG_API_HASH env vars (from my.telegram.org).")
        self.channel = channel
        self.client = TelegramClient(str(session_path), int(api_id), api_hash)
        self.client.start()  # prompts for phone/code/2FA or QR on first login
        self.entity = self.client.get_entity(channel)

    def put(self, blob_id: str, data: bytes) -> str:
        import io
        buf = io.BytesIO(data)
        buf.name = blob_id
        msg = self.client.send_file(self.entity, buf, caption=blob_id, force_document=True)
        return str(msg.id)

    def get(self, ref: str) -> bytes:
        msg = self.client.get_messages(self.entity, ids=int(ref))
        if msg is None:
            raise FileNotFoundError(f"Telegram message {ref} not found")
        return self.client.download_media(msg, file=bytes)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def upload_file(src: Path, backend: Backend, key: bytes,
                chunk_size: int = DEFAULT_CHUNK_SIZE, delay_seconds: float = 0) -> Manifest:
    aes = AESGCM(key)
    file_id = uuid.uuid4().hex
    whole = hashlib.sha256()
    chunks: list[ChunkRef] = []
    size = 0
    with src.open("rb") as fh:
        index = 0
        while True:
            plain = fh.read(chunk_size)
            if not plain:
                break
            whole.update(plain)
            size += len(plain)
            nonce = secrets.token_bytes(12)
            aad = f"{file_id}:{index}".encode()
            cipher = aes.encrypt(nonce, plain, aad)
            blob_id = f"{uuid.uuid4().hex}.bin"
            ref = backend.put(blob_id, cipher)
            chunks.append(ChunkRef(
                index=index, blob_id=blob_id,
                nonce_b64=base64.b64encode(nonce).decode(),
                plain_size=len(plain), cipher_size=len(cipher),
                sha256_plain=sha256_bytes(plain), backend_ref=ref))
            index += 1
            if delay_seconds:
                time.sleep(delay_seconds)  # be gentle: avoid flood/abuse triggers
    if size == 0:  # empty file: one empty encrypted chunk
        nonce = secrets.token_bytes(12)
        cipher = aes.encrypt(nonce, b"", f"{file_id}:0".encode())
        blob_id = f"{uuid.uuid4().hex}.bin"
        ref = backend.put(blob_id, cipher)
        chunks.append(ChunkRef(0, blob_id, base64.b64encode(nonce).decode(),
                               0, len(cipher), sha256_bytes(b""), ref))
    return Manifest(1, file_id, src.name, size, whole.hexdigest(), chunk_size, chunks)


def download_file(manifest: Manifest, backend: Backend, key: bytes, dest: Path) -> Path:
    aes = AESGCM(key)
    dest.parent.mkdir(parents=True, exist_ok=True)
    whole = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".part")
    with tmp.open("wb") as out:
        for chunk in sorted(manifest.chunks, key=lambda c: c.index):
            cipher = backend.get(chunk.backend_ref)
            if len(cipher) != chunk.cipher_size:
                raise ValueError(f"Chunk {chunk.index}: size mismatch")
            plain = aes.decrypt(base64.b64decode(chunk.nonce_b64), cipher,
                                f"{manifest.file_id}:{chunk.index}".encode())
            if sha256_bytes(plain) != chunk.sha256_plain:
                raise ValueError(f"Chunk {chunk.index}: hash mismatch (tampered/corrupt)")
            whole.update(plain)
            out.write(plain)
    if whole.hexdigest() != manifest.sha256:
        tmp.unlink(missing_ok=True)
        raise ValueError("Whole-file hash mismatch (tampered/corrupt)")
    shutil.move(tmp, dest)
    return dest
