# TeleSafeDrive Hybrid for Windows

Run **TeleSafeDriveHybrid.exe** as your regular Windows user. The executable is unsigned. Windows x64 requires [WinFsp](https://winfsp.dev/rel/).

## Switch from an earlier build

1. Finish pending uploads, close open files, unmount and exit the old application. All three builds share a Telegram session. Use one computer at a time.
2. Launch Hybrid, enter your [Telegram API credentials](https://my.telegram.org/apps), choose T and sign in if asked.
3. Pick a private broadcast channel you own. Everyone with access to the channel can see ordinary files, names and folder paths. Check its membership and disable auto-delete.
4. Enter the same archive passphrase you used before. If you expected an archive and see a new archive prompt, cancel and check the channel. For a new archive, save a strong unique passphrase separately. It cannot be recovered.
5. Click Open drive. Test with a small disposable document. Copy it to Documents, wait for the name to appear in the app, then check the attachment in Telegram on your phone. Send a different document from the phone and check Documents after about 12 seconds. Use Sync now and refresh Explorer if needed.

## Which files can I see on mobile?

| Windows location | Telegram behavior |
| --- | --- |
| T:\Private and its subfolders | Encrypted chunks and an encrypted catalog. Open through Hybrid with your passphrase. |
| T:\Documents, Photos, Videos, Music, the drive root and other folders | Ordinary file attachment with its relative path in the caption. Open or download it from the channel. Playback depends on the phone and format. |
| T:\Documents\Private | Ordinary attachment. Only the top-level Private folder enables encryption. |

Earlier encrypted files appear inside Private with their original paths. They remain encrypted. To share one with the channel, copy it from Private to an ordinary folder under a new name. Moving a previously posted file into Private cannot remove the ordinary post. The app never removes existing channel posts or the old local mirror.

## Phone to Windows

Post a file, photo, video or audio attachment to the selected channel. The app indexes new posts about every 12 seconds while idle and loads history on mount. Transfers, connectivity and Telegram rate limits can delay updates. Photos, Videos, Music and Documents are chosen by media type. Duplicate names receive a message ID suffix. Telegram-compressed photos may have generated names. Send as a file to preserve originals. A phone upload is always ordinary, even if its caption says Private.

The channel is a flat message history. App-generated captions preserve ordinary PC paths. Encrypted .bin files and catalog messages also remain visible in Telegram. Never delete them. Deletions and edits of old messages are not actively synchronized. Remount to rebuild the list. Avoid opening untrusted attachments.

## Limits

- Copy new, non-empty files sequentially. Keep originals and independent backups. Check the app status and reopen copies after remounting before relying on them. Explorer can finish before Telegram confirms a post. Use a different filename to retry failed transfers.
- Existing files are read-only. Renames, deletes, in-place editing and persistent empty folders are unsupported. Some Windows metadata and shortcut names are excluded.
- The app caps ordinary uploads at 2,000 MiB per file. Private supports larger files by splitting them. Windows displays a synthetic capacity, unrelated to Telegram quotas.
- No full local mirror is created. The app uses a 32 MiB read cache plus transfer buffers in RAM. Windows previews and scanners may cause reads. The local Telegram session under %LOCALAPPDATA%\TeleSafeDrive grants account access. Protect it.
- To rebuild on Windows x64 with Python 3.14 and WinFsp, install requirements-cloud.txt into a virtual environment, then run `python -m PyInstaller --noconfirm TeleSafeDriveHybrid.spec`. Run `python -m unittest discover -s tests -v` with free drive letters for simulated-channel tests.
