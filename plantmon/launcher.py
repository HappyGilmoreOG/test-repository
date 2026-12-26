"""Plant Monitor control panel: a small desktop window to start and stop the app.

Open it with:   plantmon-gui          (or:  plantmon gui)

What it does:
  - Lets you pick the configuration file, data folder and port (remembered for next time).
  - Start / Stop buttons run the web app in the background (as a separate process).
  - Shows the web addresses to type into a browser on this PC or on other PCs.
  - Shows the app's log, and can check the configuration file for mistakes.

It uses Tkinter, which comes with the standard Python installer on Windows.
The web app keeps running only while this window is open. To run it all the time,
even when nobody is logged in, install it as a Windows service instead
(deploy/windows/install-plant.ps1).
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

# Where the window remembers your choices between runs.
SETTINGS_FILE = Path.home() / ".plantmon" / "launcher.json"
PACKAGE_DIR = Path(__file__).parent
# Example configs: in the project's config/ folder, or bundled next to the package in the installed app.
REPO_CONFIG = PACKAGE_DIR.parent / "config"

# FROZEN = running from the Windows installer's program (built with PyInstaller), not from Python.
FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    # Program Files is read-only, so the installed app keeps settings and history in
    # C:\ProgramData\PlantMonitor (shared by every Windows user; kept if the app is uninstalled).
    HOME_DIR = Path(os.environ.get("PROGRAMDATA") or Path.home()) / "PlantMonitor"
else:
    HOME_DIR = Path.cwd()  # running from the project folder

DEFAULTS = {
    "mode": "plant",  # "plant" or "corporate"
    "config": str(HOME_DIR / "config" / "plant.yaml"),
    "data_dir": str(HOME_DIR / "data"),
    "port": 8080,
    "autostart": False,
}


def load_settings() -> dict:
    try:
        return {**DEFAULTS, **json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))}
    except Exception:
        return dict(DEFAULTS)


def save_settings(s: dict) -> None:
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")


def find_example(name: str) -> Path | None:
    """The example/demo configs ship in the project's config/ folder."""
    for folder in (REPO_CONFIG, Path.cwd() / "config"):
        if (folder / name).exists():
            return folder / name
    return None


class ControlPanel:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.s = load_settings()
        self.proc: subprocess.Popen | None = None
        self.log_queue: queue.Queue[str] = queue.Queue()

        root.title("Plant Monitor - Control Panel")
        root.minsize(720, 560)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        # Every value on screen lives in a Tk variable so it can be read and saved easily.
        self.mode = tk.StringVar(value=self.s["mode"])
        self.config = tk.StringVar(value=self.s["config"])
        self.data_dir = tk.StringVar(value=self.s["data_dir"])
        self.port = tk.IntVar(value=self.s["port"])
        self.password = tk.StringVar()
        self.autostart = tk.BooleanVar(value=self.s["autostart"])
        self.status = tk.StringVar(value="Stopped")

        self._build()
        self._on_mode()
        self.root.after(200, self._pump_log)
        if self.autostart.get():
            self.root.after(500, self.start)
        elif self.mode.get() == "plant" and not Path(self.config.get()).exists():
            self.root.after(400, self._welcome)

    def _welcome(self):
        """First run (e.g. just installed): offer to create a configuration in the usual place."""
        if messagebox.askyesno("Welcome to Plant Monitor",
                               "There is no plant configuration yet.\n\nCreate one now? You can try the demo plant "
                               "first, or start from the example for real PLCs and fill it in on the Setup page."):
            self.new_config(dest=self.config.get())

    # ------------------------------------------------------------------ layout
    def _build(self):
        pad = {"padx": 8, "pady": 4}
        top = ttk.Frame(self.root, padding=12)
        top.pack(fill="both", expand=True)
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Plant Monitor", font=("Segoe UI", 16, "bold")).grid(row=0, column=0, columnspan=3, sticky="w")

        # 1) What to run
        r = 1
        ttk.Label(top, text="Run as").grid(row=r, column=0, sticky="w", **pad)
        modes = ttk.Frame(top)
        modes.grid(row=r, column=1, columnspan=2, sticky="w")
        ttk.Radiobutton(modes, text="Plant (reads the PLCs)", value="plant", variable=self.mode, command=self._on_mode).pack(side="left")
        ttk.Radiobutton(modes, text="Corporate overview", value="corporate", variable=self.mode, command=self._on_mode).pack(side="left", padx=12)

        r += 1
        self.config_label = ttk.Label(top, text="Configuration file")
        self.config_label.grid(row=r, column=0, sticky="w", **pad)
        self.config_entry = ttk.Entry(top, textvariable=self.config)
        self.config_entry.grid(row=r, column=1, sticky="ew", **pad)
        self.config_buttons = ttk.Frame(top)
        self.config_buttons.grid(row=r, column=2, sticky="w")
        ttk.Button(self.config_buttons, text="Browse...", command=self.browse_config).pack(side="left")
        ttk.Button(self.config_buttons, text="New...", command=self.new_config).pack(side="left", padx=4)
        ttk.Button(self.config_buttons, text="Check", command=self.check_config).pack(side="left")

        r += 1
        ttk.Label(top, text="Data folder").grid(row=r, column=0, sticky="w", **pad)
        ttk.Entry(top, textvariable=self.data_dir).grid(row=r, column=1, sticky="ew", **pad)
        ttk.Button(top, text="Browse...", command=self.browse_data).grid(row=r, column=2, sticky="w")

        r += 1
        ttk.Label(top, text="Web port").grid(row=r, column=0, sticky="w", **pad)
        ttk.Spinbox(top, from_=1024, to=65535, textvariable=self.port, width=8).grid(row=r, column=1, sticky="w", **pad)

        r += 1
        ttk.Label(top, text="First admin password").grid(row=r, column=0, sticky="w", **pad)
        ttk.Entry(top, textvariable=self.password, show="•", width=30).grid(row=r, column=1, sticky="w", **pad)
        ttk.Label(top, text="Only used the very first time (creates user 'admin').", foreground="#666").grid(row=r, column=2, sticky="w")

        # 2) Start / stop
        r += 1
        bar = ttk.Frame(top)
        bar.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(12, 4))
        self.start_btn = ttk.Button(bar, text="▶  Start", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(bar, text="■  Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        ttk.Checkbutton(bar, text="Start automatically when this window opens", variable=self.autostart).pack(side="left", padx=12)
        self.status_label = ttk.Label(bar, textvariable=self.status, font=("Segoe UI", 11, "bold"), foreground="#666")
        self.status_label.pack(side="right")

        # 3) Addresses to open in a browser
        r += 1
        box = ttk.LabelFrame(top, text="Open in a web browser", padding=8)
        box.grid(row=r, column=0, columnspan=3, sticky="ew", pady=6)
        box.columnconfigure(0, weight=1)
        self.addresses = tk.Listbox(box, height=4, activestyle="none")
        self.addresses.grid(row=0, column=0, rowspan=2, sticky="ew")
        self.addresses.bind("<Double-Button-1>", lambda e: self.open_selected())
        ttk.Button(box, text="Open", command=self.open_selected).grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ttk.Button(box, text="Copy address", command=self.copy_selected).grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=(4, 0))
        ttk.Label(box, foreground="#666", wraplength=640, justify="left",
                  text="Other PCs on the plant network use one of the addresses that is not 'localhost'. "
                       "From outside the plant, connect through the company VPN first (see docs/remote-access.md).").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self._fill_addresses()

        # 4) Log
        r += 1
        ttk.Label(top, text="Log").grid(row=r, column=0, sticky="w", pady=(6, 0))
        r += 1
        top.rowconfigure(r, weight=1)
        self.log = tk.Text(top, height=12, wrap="none", font=("Consolas", 9), state="disabled")
        self.log.grid(row=r, column=0, columnspan=3, sticky="nsew")
        scroll = ttk.Scrollbar(top, orient="vertical", command=self.log.yview)
        scroll.grid(row=r, column=3, sticky="ns")
        self.log["yscrollcommand"] = scroll.set

    def _on_mode(self):
        """The corporate server has no configuration file; hide those controls for it."""
        corp = self.mode.get() == "corporate"
        for w in (self.config_label, self.config_entry, self.config_buttons):
            if corp:
                w.grid_remove()
            else:
                w.grid()
        if corp and self.port.get() == 8080:
            self.port.set(8090)
        elif not corp and self.port.get() == 8090:
            self.port.set(8080)
        self._fill_addresses()

    # ------------------------------------------------------------------ file pickers
    def browse_config(self):
        f = filedialog.askopenfilename(title="Choose the plant configuration", filetypes=[("YAML", "*.yaml *.yml"), ("All files", "*.*")])
        if f:
            self.config.set(f)

    def browse_data(self):
        d = filedialog.askdirectory(title="Choose where to keep the database")
        if d:
            self.data_dir.set(d)

    def new_config(self, dest: str | None = None):
        """Start a new configuration from the example (real PLCs) or the demo (simulator)."""
        demo = messagebox.askyesnocancel(
            "New configuration",
            "Start from the DEMO plant (simulated machines, no PLC needed)?\n\n"
            "Yes = demo plant\nNo = example for real Allen-Bradley PLCs (edit it afterwards on the Setup page)")
        if demo is None:
            return
        src = find_example("demo-plant.yaml" if demo else "plant.example.yaml")
        if not src:
            messagebox.showerror("Not found", "Could not find the example files (config/ folder of the project).")
            return
        dest = dest or filedialog.asksaveasfilename(title="Save the new configuration as", defaultextension=".yaml",
                                                    initialfile="plant.yaml", filetypes=[("YAML", "*.yaml")])
        if dest:
            Path(dest).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            self.config.set(dest)
            self.write_log(f"Created {dest} from {src.name}. Start the app, then use the Setup page to edit it.\n")

    def check_config(self):
        from .config import load_config

        try:
            cfg = load_config(Path(self.config.get()))
        except Exception as e:
            messagebox.showerror("Configuration problem", str(e))
            return
        messagebox.showinfo("Configuration OK",
                            f"{cfg.plant_name}: {len(cfg.connections)} PLC connection(s), {len(cfg.equipment)} machine(s).")

    # ------------------------------------------------------------------ start / stop
    def _command(self) -> list[str]:
        """The command that runs the web app in the background."""
        data = Path(self.data_dir.get())
        if FROZEN:
            # Installed app: the server is the console program next to this one (plantmon.exe).
            exe = Path(sys.executable)
            base = [str(exe.with_name("plantmon" + exe.suffix))]
        else:
            base = [sys.executable, "-m", "plantmon"]
        if self.mode.get() == "plant":
            return base + ["plant", "--config", self.config.get(), "--db", str(data / "plant.db"), "--port", str(self.port.get())]
        return base + ["corporate", "--db", str(data / "corporate.db"), "--port", str(self.port.get())]

    def _first_start(self) -> bool:
        """True if this data folder has no database yet, i.e. the 'admin' user is about to be created."""
        name = "plant.db" if self.mode.get() == "plant" else "corporate.db"
        return not (Path(self.data_dir.get()) / name).exists()

    def start(self):
        if self.proc and self.proc.poll() is None:
            return
        if self.mode.get() == "plant" and not Path(self.config.get()).exists():
            messagebox.showerror("No configuration", "Choose a configuration file first (or click New...).")
            return
        if self._first_start() and not self.password.get():
            # Without a password the app would make up a random one; ask for one instead.
            pw = simpledialog.askstring("First start", "This is the first start. Choose a password for the user 'admin'\n"
                                        "(at least 8 characters). You sign in to the web pages with it.", show="•", parent=self.root)
            if not pw:
                return
            if len(pw) < 8:
                messagebox.showerror("Password too short", "Use at least 8 characters.")
                return
            self.password.set(pw)
        Path(self.data_dir.get()).mkdir(parents=True, exist_ok=True)
        self._remember()
        env = dict(os.environ)
        if self.password.get():
            env["PLANTMON_ADMIN_PASSWORD"] = self.password.get()
        # pythonw.exe has no console; run the server under python.exe without opening a window.
        exe = Path(sys.executable)
        cmd = self._command()
        if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
            cmd[0] = str(exe.parent / "python.exe")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.write_log("Starting: plantmon " + " ".join(cmd[cmd.index(self.mode.get()):]) + "\n")
        try:
            env["PYTHONIOENCODING"] = "utf-8"  # the log is read back as utf-8 below
            # If this window disappears without a clean Stop (crash, Task Manager), the server notices that
            # its stdin pipe closed and shuts down, so it never keeps the port busy on its own.
            env["PLANTMON_EXIT_WITH_PARENT"] = "1"
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
                                         encoding="utf-8", errors="replace", env=env, creationflags=flags)
        except OSError as e:
            messagebox.showerror("Could not start", str(e))
            return
        threading.Thread(target=self._read_output, args=(self.proc,), daemon=True).start()
        self._set_running(True)
        self.root.after(1000, self._watch)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.write_log("Stopping...\n")
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self._set_running(False)

    def _watch(self):
        """Notice if the app stops on its own (for example, a configuration error or the port is in use)."""
        if self.proc and self.proc.poll() is not None:
            self.write_log(f"The app stopped (exit code {self.proc.returncode}). See the messages above.\n")
            self._set_running(False)
            return
        if self.proc:
            self.root.after(1000, self._watch)

    def _set_running(self, running: bool):
        self.status.set(f"Running on port {self.port.get()}" if running else "Stopped")
        self.status_label.configure(foreground="#0a7a1e" if running else "#666")
        self.start_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        self._fill_addresses()

    def _read_output(self, proc):
        for line in proc.stdout:  # runs in a background thread
            self.log_queue.put(line)

    def _pump_log(self):
        """Move log lines from the background thread into the window (Tk is not thread-safe)."""
        while not self.log_queue.empty():
            self.write_log(self.log_queue.get_nowait())
        self.root.after(200, self._pump_log)

    def write_log(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text)
        if int(self.log.index("end-1c").split(".")[0]) > 2000:  # keep the last ~2000 lines
            self.log.delete("1.0", "500.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    # ------------------------------------------------------------------ addresses
    def _fill_addresses(self):
        from .plant_app import lan_addresses

        port = self.port.get()
        self.addresses.delete(0, "end")
        for a in [f"http://localhost:{port}"] + lan_addresses(port):
            self.addresses.insert("end", a)
        self.addresses.selection_set(0)

    def _selected(self) -> str:
        sel = self.addresses.curselection()
        return self.addresses.get(sel[0] if sel else 0)

    def open_selected(self):
        webbrowser.open(self._selected())

    def copy_selected(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self._selected())
        self.write_log(f"Copied {self._selected()}\n")

    # ------------------------------------------------------------------ closing
    def _remember(self):
        self.s.update(mode=self.mode.get(), config=self.config.get(), data_dir=self.data_dir.get(),
                      port=self.port.get(), autostart=self.autostart.get())
        save_settings(self.s)

    def on_close(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno("Stop Plant Monitor?", "Closing this window stops Plant Monitor. Data collection will stop too.\n\nClose anyway?"):
                return
            self.stop()
        self._remember()
        self.root.destroy()


def main(argv: list[str] | None = None):
    """Open the window. Options (used by the "Start with Windows" shortcut):
        --start      start the web app straight away
        --minimized  open the window minimized to the taskbar
    """
    args = sys.argv[1:] if argv is None else argv
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista" if sys.platform == "win32" else "clam")
    except tk.TclError:
        pass
    icon = PACKAGE_DIR / "web" / "static" / "icons" / "icon-192.png"
    if icon.exists():
        try:
            root.iconphoto(True, tk.PhotoImage(file=str(icon)))
        except tk.TclError:
            pass
    panel = ControlPanel(root)
    if "--start" in args and not panel.autostart.get():
        root.after(500, panel.start)
    if "--minimized" in args:
        root.iconify()
    root.mainloop()


if __name__ == "__main__":
    main()
