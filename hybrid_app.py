import asyncio
import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

if not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
from concurrent.futures import Future
from tele_safe_drive.drive import Channel, Vault
from tele_safe_drive.cloud import Volume, driver
from tele_safe_drive.hybrid import Hybrid, FOLDERS
from telethon.sync import TelegramClient
from telethon.errors import SessionPasswordNeededError, FloodWaitError

HOME = Path(os.environ["LOCALAPPDATA"]) / "TeleSafeDrive"


class App:
    def __init__(self, window):
        self.w = window
        window.title("TeleSafeDrive Hybrid")
        window.geometry("660x610")
        window.minsize(600, 560)
        window.configure(bg="#102840")
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.busy = self.quitting = False
        self.stop = threading.Event()
        self.status = tk.StringVar(value="Disconnected")
        tk.Label(window, text="TeleSafeDrive Hybrid", font=("Segoe UI Semibold", 22),
                 bg="#102840", fg="white").pack(anchor="w", padx=26, pady=(16, 0))
        tk.Label(window, textvariable=self.status, font=("Segoe UI", 10), wraplength=550,
                 justify="left", bg="#102840", fg="#87e4d5").pack(anchor="w", padx=28, pady=(2, 16))
        self.body = ttk.Frame(window, padding=(28, 18))
        self.body.pack(fill="both", expand=True)
        self.login()

    def reset(self, title):
        for child in self.body.winfo_children():
            child.destroy()
        ttk.Label(self.body, text=title, font=("Segoe UI Semibold", 15)).pack(anchor="w", pady=(0, 10))

    def note(self, text):
        ttk.Label(self.body, text=text, wraplength=525, justify="left",
                  font=("Segoe UI", 10)).pack(anchor="w", pady=7)

    def login(self):
        self.busy = False
        if self.quitting:
            self.w.destroy()
            return
        self.reset("Connect your Telegram account")
        self.note("Use your own Telegram API credentials. Your login session stays in your Windows profile.")
        ttk.Button(self.body, text="Get API credentials ↗",
                   command=lambda: webbrowser.open("https://my.telegram.org/apps")).pack(anchor="w", pady=5)
        fields = []
        for label, env in [("API ID", "TG_API_ID"), ("API hash", "TG_API_HASH"), ("Drive letter", "")]:
            ttk.Label(self.body, text=label).pack(anchor="w", pady=(9, 2))
            entry = ttk.Entry(self.body, show="•" if env == "TG_API_HASH" else "", font=("Segoe UI", 11))
            entry.insert(0, os.environ.get(env, "") if env else "T")
            entry.pack(fill="x")
            fields.append(entry)
        def connect():
            aid, secret, letter = [f.get().strip() for f in fields]
            letter = letter.upper().rstrip(":")
            if not aid.isdecimal() or len(secret) != 32 or len(letter) != 1 or not "D" <= letter <= "Z":
                messagebox.showerror("Check settings", "Enter a numeric API ID, a 32-character hash and a letter D–Z.")
                return
            self.busy = True
            self.stop.clear()
            self.commands = queue.Queue()
            self.reset("Connecting…")
            ttk.Button(self.body, text="Cancel", command=self.stop.set).pack(anchor="w")
            threading.Thread(target=self.worker, args=(int(aid), secret, letter + ":"), daemon=True).start()
        ttk.Button(self.body, text="Sign in and choose channel", command=connect).pack(anchor="w", pady=16)
        self.note("Only the top-level Private folder is encrypted by this app. Other files are shared with everyone in the channel.")

    def close(self):
        if not self.busy:
            self.w.destroy()
            return
        self.quitting = True
        self.status.set("Disconnecting after the current operation…")
        self.stop.set()

    def ask(self, func, *args, **kwargs):
        replies = queue.Queue()
        def show():
            try:
                replies.put(None if self.stop.is_set() else func(*args, **kwargs))
            except Exception:
                replies.put(None)
        self.w.after(0, show)
        result = replies.get()
        if result is None or self.stop.is_set():
            raise InterruptedError
        return result

    def pick(self, choices, user):
        self.reset("Choose a private channel")
        self.note(f"Signed in as {user}. Choose a dedicated channel you own. Use one computer at a time.")
        box = ttk.Combobox(self.body, values=choices, state="readonly", font=("Segoe UI", 11))
        box.current(0)
        box.pack(fill="x", pady=12)
        self.note("Only Private uses app encryption. Copies elsewhere are posted with their names and paths as ordinary Telegram files. Existing encrypted archives remain under Private.")
        def select():
            self.commands.put(box.current())
            self.reset("Opening channel…")
        ttk.Button(self.body, text="Mount drive", command=select).pack(anchor="w", pady=10)
        ttk.Button(self.body, text="Disconnect", command=self.stop.set).pack(anchor="w")

    def dashboard(self, title, letter):
        self.reset(f"{letter}   {title[:38]}")
        self.note("Private is encrypted. All other folders post ordinary attachments to the channel. Copy new files and keep originals until verified.")
        bar = ttk.Frame(self.body)
        bar.pack(fill="x", pady=6)
        ttk.Button(bar, text="Open drive", command=lambda: os.startfile(letter + "\\")).pack(side="left")
        ttk.Button(bar, text="Unmount", command=self.stop.set).pack(side="right")
        self.note("Mobile sync every 12 seconds   •   Existing files are read-only")
        self.warning = tk.StringVar()
        ttk.Label(self.body, textvariable=self.warning, foreground="#ac3022", wraplength=520).pack(anchor="w")
        ttk.Button(bar, text="Sync now", command=lambda: self.commands.put("sync")).pack(side="left", padx=8)
        scroll = ttk.Scrollbar(self.body)
        scroll.pack(side="right", fill="y")
        self.listing = tk.Listbox(self.body, font=("Segoe UI", 10), yscrollcommand=scroll.set)
        scroll.config(command=self.listing.yview)
        self.listing.pack(fill="both", expand=True)

    def refresh(self, paths, failure):
        self.warning.set(failure)
        self.listing.delete(0, "end")
        if paths:
            self.listing.insert("end", *paths)

    def worker(self, aid, secret, letter):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        client = mapping = None
        report = lambda text: self.w.after(0, self.status.set, text)
        def prompt(text, hidden=True):
            return self.ask(simpledialog.askstring, "TeleSafeDrive Hybrid", text, show="*" if hidden else "")
        try:
            driver()
            if ctypes.windll.kernel32.GetLogicalDrives() & (1 << (ord(letter[0])-65)):
                raise ValueError(f"{letter} is already in use. Unmount the old drive or choose another letter.")
            HOME.mkdir(parents=True, exist_ok=True)
            report("Connecting to Telegram…")
            client = TelegramClient(str(HOME / "account"), aid, secret, flood_sleep_threshold=0)
            client.connect()
            if not client.is_user_authorized():
                phone = prompt("Phone number including country code", False)
                client.send_code_request(phone)
                try:
                    client.sign_in(phone, prompt("Telegram login code"))
                except SessionPasswordNeededError:
                    client.sign_in(password=prompt("Telegram two-step verification password"))
            me = client.get_me()
            report("Loading private channels…")
            channels = [d.entity for d in client.iter_dialogs() if d.is_channel and
                        getattr(d.entity, "broadcast", False) and d.entity.creator and
                        not d.entity.username and not getattr(d.entity, "usernames", None)]
            if not channels:
                raise ValueError("Create a private broadcast channel in Telegram, then reconnect.")
            report("Connected")
            self.w.after(0, self.pick, [f"{c.title}  ·  {c.id}" for c in channels], me.first_name)
            while not self.stop.is_set():
                try:
                    entity = channels[self.commands.get(timeout=.3)]
                    break
                except queue.Empty:
                    continue
            else:
                return
            channel = Channel(client, entity)
            head = channel.latest()
            root = HOME / str(me.id) / str(entity.id) / "Files"
            if head:
                password = prompt("Drive passphrase")
            else:
                if root.exists() and any(root.iterdir()):
                    raise ValueError("Local files exist but the remote catalog is missing. Check the channel before continuing.")
                password = prompt("New archive. Save a unique passphrase of at least 14 characters.\nIt cannot be recovered.")
                if len(password) < 14 or password != prompt("Confirm new drive passphrase"):
                    raise ValueError("Passphrases must match and be at least 14 characters.")
            vault = Vault(channel, password, None, head)
            del password
            jobs = queue.Queue()
            ending = threading.Event()
            def submit(fn, *args):
                future = Future()
                jobs.put((fn, args, future))
                while not ending.is_set():
                    try:
                        return future.result(timeout=.2)
                    except TimeoutError:
                        if future.done():
                            return future.result()
                raise InterruptedError("Unmounting")
            report("Reading channel attachments…")
            stream = Hybrid(vault, report)
            stream.poll(initial=True)
            if self.stop.is_set():
                return
            mapping = Volume(stream, letter, submit)
            mapping.start()
            self.w.after(0, self.dashboard, entity.title, letter)
            report("Connected  •  mobile sync active")
            state = None
            try:
                while mapping.thread.is_alive():
                    if self.stop.is_set():
                        if not mapping.pending:
                            break
                        self.stop.clear()
                        self.quitting = False
                        report("Finish copying and close open files before unmounting.")
                    if not self.commands.empty():
                        self.commands.get_nowait()
                        if not stream.sync_error:
                            stream.next_poll = 0
                    if not mapping.pending:
                        stream.poll()
                    if state != (stream.version, mapping.failure, stream.sync_error):
                        state = (stream.version, mapping.failure, stream.sync_error)
                        self.w.after(0, self.refresh, sorted(stream.vault.files),
                                     "  ".join(filter(None, state[1:])))
                        for folder in ("", *FOLDERS):
                            ctypes.windll.shell32.SHChangeNotify(0x1000, 0x2005, letter + "\\" + folder, None)
                    try:
                        fn, args, future = jobs.get(timeout=.2)
                    except queue.Empty:
                        loop.run_until_complete(asyncio.sleep(.01))
                        continue
                    try:
                        future.set_result(fn(*args))
                    except Exception as exc:
                        future.set_exception(exc)
                    finally:
                        del fn, args, future
                if mapping.error:
                    raise mapping.error
            finally:
                ending.set()
        except InterruptedError:
            pass
        except Exception as e:
            self.w.after(0, messagebox.showerror, "TeleSafeDrive Hybrid", str(e) or type(e).__name__)
        finally:
            try:
                if mapping:
                    mapping.close()
            except Exception as e:
                self.w.after(0, messagebox.showerror, "Unmount failed", str(e))
            try:
                if client:
                    client.disconnect()
            finally:
                loop.close()
                report("Disconnected")
                self.w.after(0, self.login)


if __name__ == "__main__":
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, "Local\\TeleSafeDriveDesktop")
    if ctypes.get_last_error() == 183:
        ctypes.windll.user32.MessageBoxW(None, "Close the previous TeleSafeDrive window before starting Hybrid.", "TeleSafeDrive Hybrid", 64)
        sys.exit()
    window = tk.Tk()
    app = App(window)
    if "--smoke-test" in sys.argv:
        driver()
        window.after(300, window.destroy)
    window.mainloop()
