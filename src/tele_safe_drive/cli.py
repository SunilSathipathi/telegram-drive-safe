#!/usr/bin/env python3
"""CLI: init-key | upload | download. Local backend for dev, Telegram for real use."""
import argparse
import sys
from pathlib import Path

from .core import (DEFAULT_CHUNK_SIZE, LocalBackend, Manifest, TelegramBackend,
                   download_file, generate_key, load_key, save_key, upload_file)


def backend_from(args):
    if args.backend == "local":
        return LocalBackend(Path(args.local_folder))
    return TelegramBackend(args.channel, Path(args.session))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="tele-safe-drive")
    sub = p.add_subparsers(dest="cmd", required=True)

    k = sub.add_parser("init-key", help="generate encryption key (keep it backed up!)")
    k.add_argument("--key-file", default="tele-safe-drive.key")

    for name in ("upload", "download"):
        s = sub.add_parser(name)
        s.add_argument("--key-file", default="tele-safe-drive.key")
        s.add_argument("--backend", choices=["local", "telegram"], default="local")
        s.add_argument("--local-folder", default="local-channel")
        s.add_argument("--channel", help="private Telegram channel username/id")
        s.add_argument("--session", default="tele-safe-drive.session",
                       help="Telethon session path (keep outside repo, treat as password)")
        if name == "upload":
            s.add_argument("file")
            s.add_argument("--manifest-out", required=True)
            s.add_argument("--chunk-mb", type=int, default=DEFAULT_CHUNK_SIZE // (1024 * 1024))
            s.add_argument("--delay-seconds", type=float, default=2.0,
                           help="pause between chunk uploads (rate-limit safety)")
        else:
            s.add_argument("--manifest", required=True)
            s.add_argument("--out", required=True)

    args = p.parse_args(argv)
    if args.cmd == "init-key":
        save_key(Path(args.key_file), generate_key())
        print(f"Key written to {args.key_file}. Back it up in a password manager.")
        print("Without this key, uploaded files cannot be recovered.")
        return 0

    key = load_key(Path(args.key_file))
    backend = backend_from(args)
    if args.cmd == "upload":
        manifest = upload_file(Path(args.file), backend, key,
                               chunk_size=args.chunk_mb * 1024 * 1024,
                               delay_seconds=args.delay_seconds)
        Path(args.manifest_out).write_text(manifest.to_json())
        print(f"Uploaded {manifest.original_name}: {manifest.size} bytes, "
              f"{len(manifest.chunks)} encrypted chunk(s). Manifest: {args.manifest_out}")
    else:
        manifest = Manifest.from_json(Path(args.manifest).read_text())
        out = download_file(manifest, backend, key, Path(args.out))
        print(f"Downloaded and verified: {out} ({manifest.size} bytes, sha256 OK)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
