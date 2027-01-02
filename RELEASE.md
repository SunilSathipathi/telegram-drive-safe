## Fixed in v0.2.1

Opening ordinary Telegram photos and documents from the mounted drive now uses Telethon’s asynchronous download iterator. This fixes a v0.2.0 failure that could make Windows Photos report a corrupt image or cause File Explorer to stop copying files with error `0x8007045D`.

**Upgrading from v0.2.0** — Unmount the drive, exit TeleSafeDrive and run the new installer or replace the portable EXE. Reconnect to the same channel with your existing passphrase. No archive conversion or re-upload is needed.

The regression tests use Telethon’s real download iterator with simulated network responses. They decode a PNG directly from a mounted drive and verify copies of an image and a document byte for byte.

## Downloads

**Windows x64** · Choose **TeleSafeDrive-Setup.exe** for a Start menu shortcut and uninstall support. The installer can help install WinFsp. For portable use, install [WinFsp](https://winfsp.dev/rel/) and run **TeleSafeDriveHybrid.exe**. No Python required for either download. These builds are unsigned. Compare the SHA-256 digest with SHA256SUMS.txt.

Close previous builds before launching. Choose a private Telegram broadcast channel you own. Only the top-level **Private** folder has additional encryption. Every other folder posts normal attachments with visible names and paths.

This is an early release. Keep separate backups. Automated tests exercise Windows drive access with a simulated channel. Try a small disposable file on your real account before relying on transfers.

[First connection and limits](https://github.com/SunilSathipathi/telegram-drive-safe#first-connection)
