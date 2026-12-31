# TeleSafeDrive Hybrid

Mount your own private Telegram channel as a Windows drive. Copy a PDF into **T:\Documents**, then open it in Telegram on your phone. Send a photo from your phone and find it under **T:\Photos**. Files load on demand without a full local mirror.

**Windows x64** · [Download the installer](https://github.com/SunilSathipathi/telegram-drive-safe/releases/latest/download/TeleSafeDrive-Setup.exe) · [Portable EXE](https://github.com/SunilSathipathi/telegram-drive-safe/releases/latest/download/TeleSafeDriveHybrid.exe) · [Releases and checksums](https://github.com/SunilSathipathi/telegram-drive-safe/releases/latest)

> **Only T:\Private is encrypted by the app.** Everyone in the channel can read ordinary files, including their names and paths. Keep independent backups. This early release supports new file copies and reading existing files.

## Install on Windows

### Option 1 · Desktop installer

1. Open [Releases](https://github.com/SunilSathipathi/telegram-drive-safe/releases) and download **TeleSafeDrive-Setup.exe** under Assets. Sign in to GitHub if the repository is private.
2. Run setup and follow the prompts. Allow the WinFsp driver installation if needed. Windows may ask for an administrator. If WinGet is unavailable, install [WinFsp](https://winfsp.dev/rel/) and retry setup.
3. Launch **TeleSafeDrive Hybrid** from Start. Continue to [First connection](#first-connection).

### Option 2 · Portable EXE

Install [WinFsp](https://winfsp.dev/rel/) once. Download **TeleSafeDriveHybrid.exe** from the same release and double-click it. Both EXE options include Python. The portable build still stores a Telegram session in your Windows profile.

The EXEs are unsigned. Before opening a download, compare its hash with **SHA256SUMS.txt** from that release. In PowerShell, from the download folder, run `Get-FileHash .\TeleSafeDrive-Setup.exe`.

### Option 3 · Run from source

Use this option if you want to inspect or change the app, or if a release is still building. In PowerShell install any missing prerequisites.

```powershell
winget install -e --id WinFsp.WinFsp
winget install -e --id Python.Python.3.14
winget install -e --id Git.Git
```

Reopen PowerShell, then run the following commands.

```powershell
git clone https://github.com/SunilSathipathi/telegram-drive-safe.git
cd telegram-drive-safe
.\Start.cmd
```

Or download **Code → Download ZIP**, extract the ZIP and double-click **Start.cmd**. The first launch creates a local Python environment and installs dependencies. Subsequent launches reuse it. If PowerShell script execution is restricted, use an EXE or the [manual commands](#manual-commands).

## First connection

1. In Telegram create a **private channel** that you own. Choose a broadcast channel, keep auto-delete off and review its members.
2. Sign in to [my.telegram.org](https://my.telegram.org/apps). Under **API development tools**, create an application if needed and copy your own **API ID** and **API hash** into the desktop app. Never post these in an issue.
3. Choose a free drive letter such as **T**, sign in with your phone number and Telegram code, and enter two-step verification if prompted.
4. Select your channel and click **Mount drive**. Save the new drive passphrase in a password manager. Existing users should enter their original passphrase.
5. Click **Open drive**. Copy a small test document to **Documents**. Confirm the post on your phone, then send a different attachment from Telegram and check the drive after about 12 seconds. Use **Sync now** or refresh Explorer if needed.

Keep the app running while using the drive. Close files and click **Unmount** before exiting. To update, unmount, close the app and run the new setup. Uninstall from **Settings → Apps → Installed apps**. Uninstalling leaves your Telegram session and the shared WinFsp driver in place. To revoke access, use Telegram **Settings → Devices** and remove the matching session.

## Where files go

| Location | What happens |
| --- | --- |
| Photos, Videos, Music, Documents and other ordinary folders | One Telegram attachment per file, with the relative path in its caption. |
| Private and its subfolders | Encrypted chunks and an encrypted catalog. Open these through the desktop app. |
| Files sent from Telegram | Sorted into ordinary folders by media type. Send as a file to preserve originals. |
| Older encrypted archives | Listed under Private. No automatic decryption or reposting. |

Only the top-level Private folder protects files. A folder named Documents\Private is ordinary. Do not delete encrypted messages or catalog posts. A lost passphrase cannot be recovered.

## Limits and troubleshooting

- **T is busy** — close the old app and unmount its drive or use another letter. One computer per archive.
- **No channels listed** — check the signed-in account, channel ownership and private status. Groups are unsupported.
- **File missing** — check the app for transfer errors. Windows can finish copying before Telegram confirms the post. Verify a copy after remounting. Edits and deletions of old posts require a remount.
- **Copy failed** — use a new filename and a sequential copy. Existing files are read-only. Empty ordinary files, renaming, deletion and in-place editing are unsupported. Ordinary uploads are capped at 2,000 MiB each. Private supports larger files in chunks.
- **Disk capacity** — Explorer shows a virtual capacity. Telegram provides no storage guarantee. The app uses a 32 MiB read cache plus transfer buffers. Previews and antivirus scans can trigger reads.
- **Protect your login** — the session in `%LOCALAPPDATA%\TeleSafeDrive` grants account access. Never upload it or share login codes. [Detailed guide](GUIDE.md)

## Manual commands

With Python 3.14 x64 and WinFsp installed, run these from the repository in PowerShell.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-cloud.txt
.\.venv\Scripts\python.exe hybrid_app.py
```

## Test and package

Run `.\setup\Start.ps1 -Test -Smoke` to exercise the desktop startup and temporary drive letters using simulated Telegram data. These tests do not sign in to a live account. To build both EXEs and checksums in **dist**, install Inno Setup 6, put ISCC.exe on PATH and run `.\setup\Start.ps1 -Test -Build -Smoke`.

The [Windows workflow](.github/workflows/windows.yml) tests pull requests and main. A successful main build publishes each VERSION once. To prepare a release, update VERSION, pyproject.toml, setup/TeleSafeDrive.iss and RELEASE.md together. [Build history](https://github.com/SunilSathipathi/telegram-drive-safe/actions)

An independent project using [Telethon](https://github.com/LonamiWebs/Telethon) and [WinFsp](https://winfsp.dev/). No affiliation with Telegram.
On GitHub-hosted Windows machines the mounted test volume is write-protected. CI invokes the same create, write and close callbacks directly, then reads the resulting files through WinFsp. On a local Windows desktop the default tests also copy through Windows itself.
