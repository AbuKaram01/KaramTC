# SPDX-FileCopyrightText: 2026 AbuKaram01
# SPDX-License-Identifier: AGPL-3.0-or-later

r"""Windows start-up support: what Textrium needs before GTK can be imported.

main.py calls this first thing, and only on Windows. The module does not import GTK itself (its purpose is to make
that import possible), so it stays usable from the install script's "does GTK load?" check.

* prepare_runtime() first loads the Visual C++ runtime DLLs that the installer carries (<application
  folder>\vcruntime), so that ctranslate2 and onnxruntime (the Audio/Video tab) load on a computer without the
  Visual C++ Redistributable. It then tells Python and the dynamic linker where the GTK 4 + libadwaita runtime is:
  the folder in TEXTRIUM_GTK_DIR, else the one that came inside the installer (<application folder>\gtk, beside the
  .venv), else the one scripts/install-windows.ps1 downloads by default (<data folder>\gtk, the folder GLib reports
  as the application's data folder).
* log_errors_without_a_console() gives a program started with pythonw.exe (the Start menu entry) somewhere to write
  its errors: it has no console, so they would vanish.
* apply_icon_to_own_windows() and send_toast() are for the running program: GTK 4 has no icon API on Windows, so the
  title bar and the taskbar get Textrium's icon this way, and GLib has no notification backend there, so "the job is
  finished" is shown as a Windows toast.
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys
import time
from xml.sax.saxutils import escape

from config import APP_ID, fallback_base_dir

GTK_DIR_VARIABLE = "TEXTRIUM_GTK_DIR"
LOG_FILE_NAME = "textrium.log"
ICON_FILE_NAME = "textrium.ico"
# The process creation flag that keeps a console window from flashing up for the PowerShell that shows a toast.
_CREATE_NO_WINDOW = 0x08000000
# A log bigger than this is started afresh rather than growing forever.
_LOG_LIMIT_BYTES = 1_000_000

# os.add_dll_directory() hands back an object; keep it so that the folder stays registered.
_dll_directories: list = []
# Libraries loaded by hand (the Visual C++ runtime): kept for as long as the process lives.
_loaded_runtime: list = []


def is_windows() -> bool:
    """Return True when running on Windows."""
    return sys.platform == "win32"


def data_folder() -> str:
    """Return the application's data folder, as GLib reports it (found without GLib, which cannot be loaded yet)."""
    return os.path.join(os.environ.get("XDG_DATA_HOME") or fallback_base_dir("data"), APP_ID)


def application_folder() -> str:
    """Return the folder of the installation: the parent of the virtual environment.

    It is the folder that holds ``.venv``, ``src`` and ``gtk``.
    """
    return os.path.dirname(os.path.abspath(sys.prefix))


def runtime_candidates() -> list[str]:
    """Return the folders where a GTK runtime may be, best first.

    In order: the folder that was named (TEXTRIUM_GTK_DIR), the one inside the installer, the downloaded one.
    """
    named = os.environ.get(GTK_DIR_VARIABLE)
    candidates = [named] if named else []
    candidates += [os.path.join(application_folder(), "gtk"), os.path.join(data_folder(), "gtk")]
    return candidates


def runtime_folder() -> str | None:
    """Return the GTK runtime folder (the one holding bin, lib and share), or None if there is none."""
    for candidate in runtime_candidates():
        if os.path.isdir(os.path.join(candidate, "bin")):
            return candidate
    return None


def _put_first(variable: str, folder: str) -> None:
    """Put *folder* at the front of the path-list environment variable *variable*."""
    current = os.environ.get(variable)
    os.environ[variable] = folder + os.pathsep + current if current else folder


def prepare_runtime() -> str | None:
    """Make the bundled Visual C++ runtime and the GTK runtime's DLLs and typelibs findable by this process.

    Run before GTK is loaded, so that the GTK import (and, later, the ctranslate2 and onnxruntime imports) works
    afterwards. Does nothing outside Windows.

    Returns:
        The GTK runtime folder, or None when nothing was done for GTK (not Windows, or no runtime found: the import
        then fails with its own message, which log_errors_without_a_console keeps for a console-less start).
    """
    if not is_windows():
        return None
    set_app_user_model_id()
    # First, because GTK's own DLLs may need msvcp140.dll too.
    vcruntime = find_vcruntime()
    if vcruntime is not None:
        configure_vcruntime(vcruntime)
    root = runtime_folder()
    if root is None:
        return None
    bin_folder = os.path.join(root, "bin")
    # Python 3.8+ looks for the DLLs that an extension module needs only in folders registered with
    # add_dll_directory (PATH is no longer searched for them), but the runtime's own helper programs
    # and plugins still rely on PATH. A folder that cannot be registered is still put on PATH.
    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is not None:
        try:
            _dll_directories.append(add_dll_directory(bin_folder))
        except OSError:
            pass
    _put_first("PATH", bin_folder)
    typelibs = os.path.join(root, "lib", "girepository-1.0")
    if os.path.isdir(typelibs):
        _put_first("GI_TYPELIB_PATH", typelibs)
    return root


# --- The Visual C++ runtime ---

def find_vcruntime() -> str | None:
    """Return the folder of Visual C++ runtime DLLs that the installer carries, or None if there is none.

    It is the ``vcruntime`` folder inside the application folder; it counts only if it holds at least one DLL.
    """
    folder = os.path.join(application_folder(), "vcruntime")
    try:
        has_libraries = any(name.lower().endswith(".dll") for name in os.listdir(folder))
    except OSError:
        return None
    return folder if has_libraries else None


def _load_library(path: str) -> None:
    """Load the DLL at *path* and keep it loaded for as long as the process lives."""
    import ctypes

    # Loaded by full path: what the DLL itself needs is looked for beside it too.
    _loaded_runtime.append(ctypes.WinDLL(path))


def configure_vcruntime(folder: str) -> list[str]:
    """Make this process use the Visual C++ runtime DLLs of *folder* (msvcp140.dll, vcomp140.dll ...).

    ctranslate2 and onnxruntime import msvcp140.dll, which only a computer that has the Visual C++ Redistributable
    has; the installer carries copies. They are loaded here, before any of those libraries is imported: a library
    loaded later finds a DLL of that name already in the process and uses it, so the copy that came with Textrium is
    the one that runs, on a computer with or without the Redistributable (and one with an older Redistributable
    cannot give a library a runtime that is too old for it).

    The folder is also made known for DLLs that are looked up later and for programs started from here. Python's own
    vcruntime140.dll is not part of it: python.exe already has it loaded.

    Returns:
        The names of the DLLs that were loaded. One that cannot be loaded is skipped, leaving the system to supply
        it (or not).
    """
    add_dll_directory = getattr(os, "add_dll_directory", None)
    if add_dll_directory is not None:
        try:
            _dll_directories.append(add_dll_directory(folder))
        except OSError:
            pass
    _put_first("PATH", folder)
    try:
        # Case-insensitive, so that msvcp140.dll comes before msvcp140_1.dll.
        names = sorted((name for name in os.listdir(folder) if name.lower().endswith(".dll")), key=str.lower)
    except OSError:
        return []
    loaded: list[str] = []
    for name in names:
        if name.lower().startswith("vcruntime"):
            # python.exe has its own loaded; a second copy would be a second C runtime.
            continue
        try:
            _load_library(os.path.join(folder, name))
        except OSError:
            continue
        loaded.append(name)
    return loaded


def log_path() -> str:
    """Return the path of the log file written by log_errors_without_a_console."""
    return os.path.join(data_folder(), LOG_FILE_NAME)


def _redirect_c_streams(stream) -> None:
    """Point the process's own stdout/stderr at *stream*, so that what GLib and GTK print from C ends up there too."""
    for descriptor in (1, 2):
        try:
            os.dup2(stream.fileno(), descriptor)
        except OSError:
            pass


def log_errors_without_a_console() -> bool:
    """Send everything the program prints to textrium.log when there is no console.

    pythonw.exe leaves sys.stdout and sys.stderr as None; in that case everything the program prints, tracebacks
    included, is appended to textrium.log in the data folder.

    Returns:
        True if the log is now in use. Nothing is done with a console, or outside Windows.
    """
    if not is_windows() or (sys.stdout is not None and sys.stderr is not None):
        return False
    path = log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        mode = "w" if os.path.exists(path) and os.path.getsize(path) > _LOG_LIMIT_BYTES else "a"
        # The log lives as long as the program, so it cannot be a ``with`` block.
        stream = open(path, mode, encoding="utf-8", errors="replace", buffering=1)  # noqa: SIM115
    except OSError:
        return False
    stream.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} Textrium is starting\n")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream
    _redirect_c_streams(stream)
    return True


# --- Taskbar identity and icon ---

def set_app_user_model_id() -> None:
    """Give the process its own taskbar identity instead of sharing python.exe's. Errors are ignored."""
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # type: ignore[attr-defined]
    except Exception:
        pass


def icon_file() -> str | None:
    """Return the path of the multi-size ``.ico`` of the application, or None where it is not present.

    It is looked for in the project folder (a checkout) and in the application folder (an installation); both hold
    ``data\\windows``.
    """
    sources = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for base in (sources, application_folder()):
        candidate = os.path.join(base, "data", "windows", ICON_FILE_NAME)
        if os.path.isfile(candidate):
            return candidate
    return None


def apply_icon_to_own_windows() -> None:
    """Best effort: set the title-bar and taskbar icon of this process's visible top-level windows.

    GTK 4 has no icon API on Windows, so the window would show python's icon. Failure is silent: the application
    works the same without it. Does nothing outside Windows.
    """
    icon = icon_file()
    if not is_windows() or icon is None:
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
        ]
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        # Win32 constants: IMAGE_ICON, LR_LOADFROMFILE and WM_SETICON.
        image_icon, load_from_file, wm_seticon = 1, 0x10, 0x80
        # GetSystemMetrics indices 11/12 and 49/50 are SM_CXICON/SM_CYICON and SM_CXSMICON/SM_CYSMICON: the sizes
        # the shell uses for the large (taskbar, Alt+Tab) and the small (title bar) icon.
        big = user32.LoadImageW(None, icon, image_icon, user32.GetSystemMetrics(11), user32.GetSystemMetrics(12),
                                load_from_file)
        small = user32.LoadImageW(None, icon, image_icon, user32.GetSystemMetrics(49), user32.GetSystemMetrics(50),
                                  load_from_file)
        own_pid = os.getpid()

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _lparam):
            # EnumWindows callback; returning True continues the enumeration.
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid and user32.IsWindowVisible(hwnd):
                # WM_SETICON's wParam selects the slot: 1 = ICON_BIG, 0 = ICON_SMALL.
                if big:
                    user32.SendMessageW(hwnd, wm_seticon, 1, big)
                if small:
                    user32.SendMessageW(hwnd, wm_seticon, 0, small)
            return True

        user32.EnumWindows(visit, 0)
    except Exception:
        pass


# --- Notifications ---
#
# GLib's Gio.Notification has no Windows backend, so "your job is finished" would never appear. A toast is raised
# through Windows PowerShell 5.1 (it ships with Windows 10 and 11 and projects the WinRT toast API), which needs no
# extra Python package.

def toast_script(title: str, body: str, app_id: str = APP_ID) -> str:
    """Return the PowerShell program that shows one toast. The text is XML-escaped, then quoted for PowerShell."""
    def quote(text: str) -> str:
        return "'" + text.replace("'", "''") + "'"

    xml = (
        '<toast><visual><binding template="ToastGeneric">'
        f"<text>{escape(title)}</text><text>{escape(body)}</text>"
        "</binding></visual></toast>"
    )
    manager = "Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications"
    xml_document = "Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument"
    return "\n".join([
        "$ErrorActionPreference = 'Stop'",
        f"[{manager}, ContentType = WindowsRuntime] | Out-Null",
        f"[{xml_document}, ContentType = WindowsRuntime] | Out-Null",
        "$document = New-Object Windows.Data.Xml.Dom.XmlDocument",
        f"$document.LoadXml({quote(xml)})",
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($document)",
        f"[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier({quote(app_id)}).Show($toast)",
    ])


def powershell_command(script: str) -> list[str]:
    """Return the ``powershell.exe`` arguments that run *script* without quoting problems.

    The script is passed as base64 of its UTF-16LE bytes, the encoding that ``-EncodedCommand`` expects.
    """
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
        "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded,
    ]


def register_toast_app(display_name: str = "Textrium") -> None:
    """Register the application's identity so toasts carry its name and icon (per user, no admin rights)."""
    import winreg  # Windows only.

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}") as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
        icon = icon_file()
        if icon is not None:
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, icon)


def send_toast(title: str, body: str) -> bool:
    """Show a Windows toast.

    Returns:
        False when it could not even be attempted (not Windows, the registration failed, or PowerShell could not be
        started). True only means that the PowerShell process was started; the toast is raised asynchronously and
        its outcome is not checked.
    """
    if not is_windows():
        return False
    try:
        register_toast_app()
        subprocess.Popen(
            powershell_command(toast_script(title, body)),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
    except Exception:
        return False
    return True
