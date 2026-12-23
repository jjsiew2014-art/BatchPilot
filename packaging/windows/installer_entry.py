"""Self-contained Windows GUI & CLI Installer / Upgrader / Uninstaller for BatchPilot v1.1.1."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

APP_NAME = "BatchPilot"
APP_VERSION = "1.1.1"
BUILD_NUMBER = 111
PAYLOAD_ZIP_NAME = "YTBatchStudio_payload.zip"
ICON_FILENAME = "batchpilot_icon.ico"


def _default_install_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app_data) / "Programs" / "BatchPilot"


def _default_user_data_dir() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app_data) / "YTBatchStudio"


def _resource_path(filename: str) -> Path | None:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = Path(meipass) / filename
        if p.is_file():
            return p
    local_p = Path(__file__).resolve().parent / filename
    if local_p.is_file():
        return local_p
    return None


def _payload_zip_path() -> Path:
    p = _resource_path(PAYLOAD_ZIP_NAME)
    if p is not None:
        return p
    raise FileNotFoundError(f"Installer payload not found ({PAYLOAD_ZIP_NAME})")


def _start_menu_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / f"{APP_NAME}.lnk"
    )


def _legacy_start_menu_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "YT Batch Studio.lnk"
    )


def _desktop_shortcut_path() -> Path:
    return Path.home() / "Desktop" / f"{APP_NAME}.lnk"


def _create_shortcut(lnk: Path, target_exe: Path) -> None:
    lnk.parent.mkdir(parents=True, exist_ok=True)
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($env:YTBS_LNK_PATH); "
        "$sc.TargetPath = $env:YTBS_TARGET_EXE; "
        "$sc.WorkingDirectory = $env:YTBS_WORK_DIR; "
        "$sc.IconLocation = ($env:YTBS_TARGET_EXE + ',0'); "
        "$sc.Description = 'BatchPilot Desktop'; "
        "$sc.Save()"
    )
    env = os.environ.copy()
    env["YTBS_LNK_PATH"] = str(lnk)
    env["YTBS_TARGET_EXE"] = str(target_exe)
    env["YTBS_WORK_DIR"] = str(target_exe.parent)
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _stop_running_app_in_dir(install_dir: Path) -> None:
    """Stop any running YTBatchStudio.exe / ytbs-core.exe inside `install_dir` or legacy install dir."""
    local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    legacy_dir = (Path(local_app_data) / "Programs" / "YTBatchStudio").resolve()
    ps = (
        "$d1 = $env:YTBS_INSTALL_DIR.ToLower(); "
        "$d2 = $env:YTBS_LEGACY_INSTALL_DIR.ToLower(); "
        "Get-CimInstance Win32_Process -Filter \"Name='YTBatchStudio.exe' OR Name='ytbs-core.exe'\" "
        "| Where-Object { $_.ExecutablePath -and ($_.ExecutablePath.ToLower().StartsWith($d1) -or $_.ExecutablePath.ToLower().StartsWith($d2)) } "
        "| ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
    )
    env = os.environ.copy()
    env["YTBS_INSTALL_DIR"] = str(install_dir.resolve())
    env["YTBS_LEGACY_INSTALL_DIR"] = str(legacy_dir)
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        time.sleep(0.4)
    except Exception:
        pass


def install_or_upgrade(
    install_dir: Path,
    *,
    no_shortcuts: bool = False,
    create_desktop_shortcut: bool = False,
    on_progress: Callable[[int, str], None] | None = None,
) -> int:
    def _emit(pct: int, msg: str) -> None:
        if on_progress is not None:
            on_progress(pct, msg)

    payload = _payload_zip_path()
    install_dir = install_dir.resolve()
    is_upgrade = (install_dir / "YTBatchStudio.exe").is_file()
    install_dir.mkdir(parents=True, exist_ok=True)

    if is_upgrade:
        _emit(5, "Closing running BatchPilot processes...")
        _stop_running_app_in_dir(install_dir)

    _emit(10, "Preparing installation directory...")
    # Remove old binaries before extracting so stale PYDs from prior versions don't linger
    # User data in %LOCALAPPDATA%\YTBatchStudio is completely untouched!
    for sub in ("_internal", "bin"):
        old_sub = install_dir / sub
        if old_sub.exists():
            shutil.rmtree(old_sub, ignore_errors=False)

    _emit(15, "Extracting BatchPilot files...")
    with zipfile.ZipFile(payload, "r") as zf:
        members = zf.infolist()
        total = max(1, len(members))
        for idx, member in enumerate(members, 1):
            zf.extract(member, install_dir)
            if idx % 25 == 0 or idx == total:
                pct = 15 + int((idx / total) * 70)
                _emit(pct, f"Extracting files ({idx}/{total})...")

    exe_path = install_dir / "YTBatchStudio.exe"
    if not exe_path.is_file():
        raise RuntimeError(f"Expected application binary missing after extraction: {exe_path}")

    _emit(88, "Registering uninstaller...")
    if getattr(sys, "frozen", False):
        self_exe = Path(sys.executable).resolve()
        uninstaller_dst = install_dir / "Uninstall.exe"
        if self_exe != uninstaller_dst:
            shutil.copy2(self_exe, uninstaller_dst)

    manifest = {
        "app_name": APP_NAME,
        "version": APP_VERSION,
        "build_number": BUILD_NUMBER,
        "upgraded": is_upgrade,
        "installed_at_utc": datetime.now(timezone.utc).isoformat(),
        "install_dir": str(install_dir),
        "user_data_dir_preserved": str(_default_user_data_dir()),
        "signed": False,
    }
    (install_dir / "install_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )

    if not no_shortcuts:
        _emit(93, "Creating Start Menu shortcut...")
        _create_shortcut(_start_menu_shortcut_path(), exe_path)
        legacy_lnk = _legacy_start_menu_shortcut_path()
        if legacy_lnk.is_file():
            try:
                legacy_lnk.unlink()
            except OSError:
                pass
        if create_desktop_shortcut:
            _emit(96, "Creating Desktop shortcut...")
            _create_shortcut(_desktop_shortcut_path(), exe_path)

    _emit(100, "Installation complete!")
    action = "Upgraded" if is_upgrade else "Installed"
    print(f"{action} {APP_NAME} v{APP_VERSION} to: {install_dir}")
    print(f"User data preserved at: {_default_user_data_dir()}")
    return 0


def uninstall(install_dir: Path, *, purge_data: bool = False) -> int:
    install_dir = install_dir.resolve()
    if not install_dir.exists():
        print(f"Install directory does not exist: {install_dir}")
        return 0

    _stop_running_app_in_dir(install_dir)
    self_exe = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None

    for item in list(install_dir.iterdir()):
        if self_exe is not None and item.resolve() == self_exe:
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=False)
        else:
            item.unlink(missing_ok=True)

    for lnk in (_start_menu_shortcut_path(), _legacy_start_menu_shortcut_path(), _desktop_shortcut_path()):
        if lnk.is_file():
            try:
                lnk.unlink()
            except OSError:
                pass

    if purge_data:
        ud = _default_user_data_dir()
        if ud.exists():
            shutil.rmtree(ud, ignore_errors=False)

    # If invoked as Uninstall.exe inside install_dir, schedule self-deletion right after process exit
    if self_exe is not None and (self_exe == install_dir / self_exe.name):
        cmd_str = f'ping 127.0.0.1 -n 2 >nul & del /f /q "{self_exe}" & rmdir "{install_dir}"'
        subprocess.Popen(
            ["cmd.exe", "/c", cmd_str],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0),
        )
    else:
        try:
            install_dir.rmdir()
        except OSError:
            pass

    print(f"Uninstalled {APP_NAME} from: {install_dir}")
    if not purge_data:
        print(f"Preserved user data at: {_default_user_data_dir()}")
    return 0


def _enable_windows_dpi_awareness() -> None:
    """Enable native per-monitor HiDPI awareness on Windows so the Setup GUI renders razor-sharp on 4K displays."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        try:
            # PROCESS_PER_MONITOR_DPI_AWARE (2) -> crisp on 4K / mixed-DPI monitors
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            return
        except Exception:
            pass
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _run_gui_installer(initial_dir: Path, *, no_shortcuts: bool = False) -> int:
    _enable_windows_dpi_awareness()
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(f"{APP_NAME} v{APP_VERSION} Setup")
    root.resizable(False, False)
    root.configure(bg="#11151E")

    dpi_scale = max(1.0, float(root.winfo_fpixels("1i")) / 96.0)

    def _s(px: int) -> int:
        return max(1, int(round(px * dpi_scale)))

    ico = _resource_path(ICON_FILENAME)
    if ico is not None:
        try:
            root.iconbitmap(str(ico))
        except Exception:
            pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("TProgressbar", troughcolor="#1E2534", background="#6366F1", bordercolor="#1E2534")

    # Header (top)
    hdr = tk.Frame(root, bg="#171C28", padx=_s(24), pady=_s(16))
    hdr.pack(fill="x", side="top")
    tk.Label(
        hdr,
        text=f"{APP_NAME}  v{APP_VERSION}",
        font=("Segoe UI", 16, "bold"),
        fg="#F8FAFC",
        bg="#171C28",
    ).pack(anchor="w")
    tk.Label(
        hdr,
        text="Take Control of your every upload.",
        font=("Segoe UI", 10),
        fg="#94A3B8",
        bg="#171C28",
    ).pack(anchor="w", pady=(_s(2), 0))

    # Footer packed BEFORE expanding body so Install / Cancel buttons are ALWAYS visible at any DPI
    foot = tk.Frame(root, bg="#171C28", padx=_s(24), pady=_s(12))
    foot.pack(fill="x", side="bottom")

    # Body
    body = tk.Frame(root, bg="#11151E", padx=_s(24), pady=_s(16))
    body.pack(fill="both", expand=True)

    tk.Label(
        body,
        text="Installation Folder",
        font=("Segoe UI", 10, "bold"),
        fg="#E2E8F0",
        bg="#11151E",
    ).pack(anchor="w")

    path_var = tk.StringVar(value=str(initial_dir))
    path_row = tk.Frame(body, bg="#11151E")
    path_row.pack(fill="x", pady=(6, 14))
    path_entry = tk.Entry(
        path_row,
        textvariable=path_var,
        font=("Segoe UI", 10),
        bg="#1B2230",
        fg="#F1F5F9",
        insertbackground="#F1F5F9",
        relief="flat",
        highlightthickness=1,
        highlightbackground="#2E374A",
        highlightcolor="#6366F1",
    )
    path_entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))

    def _browse() -> None:
        chosen = filedialog.askdirectory(initialdir=path_var.get(), title=f"Select {APP_NAME} Install Folder")
        if chosen:
            path_var.set(chosen)

    browse_btn = tk.Button(
        path_row,
        text="Browse...",
        command=_browse,
        font=("Segoe UI", 9),
        bg="#242C3D",
        fg="#E2E8F0",
        activebackground="#323C52",
        activeforeground="#FFFFFF",
        relief="flat",
        padx=12,
        pady=5,
        cursor="hand2",
    )
    browse_btn.pack(side="right")

    start_menu_var = tk.BooleanVar(value=not no_shortcuts)
    desktop_var = tk.BooleanVar(value=not no_shortcuts)
    launch_var = tk.BooleanVar(value=True)

    cb_kwargs = dict(
        font=("Segoe UI", 9),
        bg="#11151E",
        fg="#CBD5E1",
        selectcolor="#1B2230",
        activebackground="#11151E",
        activeforeground="#F8FAFC",
    )
    cb_start = tk.Checkbutton(body, text="Create Start Menu shortcut", variable=start_menu_var, **cb_kwargs)
    cb_start.pack(anchor="w", pady=2)
    cb_desk = tk.Checkbutton(body, text="Create Desktop shortcut", variable=desktop_var, **cb_kwargs)
    cb_desk.pack(anchor="w", pady=2)
    cb_launch = tk.Checkbutton(body, text=f"Launch {APP_NAME} after installation", variable=launch_var, **cb_kwargs)
    cb_launch.pack(anchor="w", pady=(2, 12))

    status_var = tk.StringVar(value=f"Ready to install {APP_NAME} v{APP_VERSION}. User data is preserved across upgrades.")
    tk.Label(
        body,
        textvariable=status_var,
        font=("Segoe UI", 9),
        fg="#94A3B8",
        bg="#11151E",
        wraplength=_s(500),
        justify="left",
    ).pack(anchor="w", pady=(0, _s(6)))

    pbar = ttk.Progressbar(body, orient="horizontal", mode="determinate", maximum=100)
    pbar.pack(fill="x", pady=(0, _s(8)))

    state = {"installing": False, "installed_exe": None, "exit_code": 0}

    def _on_close() -> None:
        if state["installing"]:
            return
        root.destroy()

    cancel_btn = tk.Button(
        foot,
        text="Cancel",
        command=_on_close,
        font=("Segoe UI", 9),
        bg="#242C3D",
        fg="#E2E8F0",
        activebackground="#323C52",
        activeforeground="#FFFFFF",
        relief="flat",
        padx=16,
        pady=6,
        cursor="hand2",
    )
    cancel_btn.pack(side="right", padx=(8, 0))

    def _finish_and_launch() -> None:
        exe = state["installed_exe"]
        if exe and launch_var.get():
            try:
                subprocess.Popen([str(exe)], cwd=str(Path(exe).parent))
            except Exception as exc:
                messagebox.showerror(f"{APP_NAME} Setup", f"Installed successfully, but failed to launch:\n{exc}")
        root.destroy()

    def _start_install() -> None:
        if state["installed_exe"] is not None:
            _finish_and_launch()
            return
        raw_dir = path_var.get().strip()
        if not raw_dir:
            messagebox.showwarning(f"{APP_NAME} Setup", "Please choose an installation folder.")
            return
        target = Path(raw_dir)
        state["installing"] = True
        for w in (path_entry, browse_btn, cb_start, cb_desk, install_btn, cancel_btn):
            w.configure(state="disabled")

        def _prog(pct: int, msg: str) -> None:
            root.after(0, lambda: (pbar.configure(value=pct), status_var.set(msg)))

        def _worker() -> None:
            try:
                install_or_upgrade(
                    target,
                    no_shortcuts=not start_menu_var.get(),
                    create_desktop_shortcut=desktop_var.get(),
                    on_progress=_prog,
                )
                exe_path = target.resolve() / "YTBatchStudio.exe"

                def _on_ok() -> None:
                    state["installing"] = False
                    state["installed_exe"] = exe_path
                    pbar.configure(value=100)
                    status_var.set(f"{APP_NAME} v{APP_VERSION} installed successfully to:\n{target.resolve()}")
                    install_btn.configure(text="Finish", state="normal")
                    cancel_btn.configure(text="Close", state="normal")

                root.after(0, _on_ok)
            except Exception as exc:
                def _on_err() -> None:
                    state["installing"] = False
                    state["exit_code"] = 1
                    status_var.set(f"Installation failed: {exc}")
                    for w in (path_entry, browse_btn, cb_start, cb_desk, install_btn, cancel_btn):
                        w.configure(state="normal")
                    messagebox.showerror(f"{APP_NAME} Setup Error", f"Installation failed:\n\n{exc}")

                root.after(0, _on_err)

        threading.Thread(target=_worker, daemon=True).start()

    install_btn = tk.Button(
        foot,
        text="Install",
        command=_start_install,
        font=("Segoe UI", 9, "bold"),
        bg="#6366F1",
        fg="#FFFFFF",
        activebackground="#4F46E5",
        activeforeground="#FFFFFF",
        relief="flat",
        padx=22,
        pady=6,
        cursor="hand2",
    )
    install_btn.pack(side="right")

    root.update_idletasks()
    win_w = max(_s(560), root.winfo_reqwidth() + _s(16))
    win_h = max(_s(440), root.winfo_reqheight() + _s(12))
    scr_w = root.winfo_screenwidth()
    scr_h = root.winfo_screenheight()
    root.geometry(f"{win_w}x{win_h}+{(scr_w - win_w) // 2}+{(scr_h - win_h) // 2}")

    root.protocol("WM_DELETE_WINDOW", _on_close)
    root.mainloop()
    return int(state["exit_code"])


def _run_gui_uninstaller(target_dir: Path, *, purge_data: bool = False) -> int:
    _enable_windows_dpi_awareness()
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    ico = _resource_path(ICON_FILENAME)
    if ico is not None:
        try:
            root.iconbitmap(str(ico))
        except Exception:
            pass

    ok = messagebox.askyesno(
        f"Uninstall {APP_NAME}",
        f"Are you sure you want to uninstall {APP_NAME} v{APP_VERSION} from:\n{target_dir}\n\n"
        f"(Your local database and channel profiles in {_default_user_data_dir()} will be preserved.)",
    )
    if not ok:
        root.destroy()
        return 0
    try:
        rc = uninstall(target_dir, purge_data=purge_data)
        messagebox.showinfo(f"Uninstall {APP_NAME}", f"{APP_NAME} has been uninstalled.")
        root.destroy()
        return rc
    except Exception as exc:
        messagebox.showerror(f"Uninstall {APP_NAME}", f"Uninstall failed:\n\n{exc}")
        root.destroy()
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} v{APP_VERSION} Installer")
    parser.add_argument("--silent", action="store_true", help="Run non-interactively")
    parser.add_argument(
        "--install-dir",
        type=Path,
        default=None,
        help="Target installation directory",
    )
    parser.add_argument("--uninstall", action="store_true", help=f"Uninstall {APP_NAME}")
    parser.add_argument(
        "--purge-data",
        action="store_true",
        help="Also delete user database and browser profiles during uninstall",
    )
    parser.add_argument(
        "--no-shortcuts",
        action="store_true",
        help="Skip Start Menu / Desktop shortcut creation",
    )
    args = parser.parse_args(argv)

    default_dir = _default_install_dir()
    if getattr(sys, "frozen", False) and Path(sys.executable).name.lower() == "uninstall.exe":
        default_dir = Path(sys.executable).resolve().parent
        args.uninstall = True

    target_dir = args.install_dir if args.install_dir is not None else default_dir

    if args.silent:
        if args.uninstall:
            return uninstall(target_dir, purge_data=args.purge_data)
        return install_or_upgrade(target_dir, no_shortcuts=args.no_shortcuts)

    if args.uninstall:
        return _run_gui_uninstaller(target_dir, purge_data=args.purge_data)
    return _run_gui_installer(target_dir, no_shortcuts=args.no_shortcuts)


if __name__ == "__main__":
    raise SystemExit(main())
