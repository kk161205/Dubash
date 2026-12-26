"""Dubash as a Windows app: it waits beside the clock and answers to one shortcut key.

Press Ctrl+Alt+D anywhere and say what you need. A small window listens, goes away while Dubash
works, and comes back when it needs you. With your own key in %APPDATA%\\Dubash\\.env it runs on
this computer. Without one it uses the public website.
"""

import ctypes
import os
import re
import socket
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from typing import Any

import uvicorn

from .config import PROGRAM, ROOT, get_settings

WEBSITE = "https://dubash.onrender.com"
SHORTCUT = "Ctrl+Alt+D"
CTRL_ALT = 0x0001 | 0x0002
NO_REPEAT = 0x4000
KEY_D = 0x44
HOTKEY_PRESSED = 0x0312
START_SPEAKING = "window.dubashListen?.()"
WIDTH, HEIGHT, EDGE = 380, 640, 16
# Dubash speaks without a click, and keeps count of time while its window is hidden.
BROWSER = "--autoplay-policy=no-user-gesture-required --disable-background-timer-throttling"
AT_START = r"Software\Microsoft\Windows\CurrentVersion\Run"
ALREADY_EXISTS = 183


def free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


def start_server(wait_seconds: float = 30) -> str:
    """Run the server inside this app, reachable only from this computer."""
    from .main import create_app

    port = free_port()
    # A windowed app has no console, so uvicorn must not look for one.
    config = uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_config=None)
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    address = f"http://127.0.0.1:{port}"
    end = time.monotonic() + wait_seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(f"{address}/api/health", timeout=2):  # noqa: S310
                return address
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Dubash did not start.")


def on_shortcut(act: Callable[[], None]) -> bool:
    """Call `act` when the shortcut is pressed anywhere in Windows. False if it is taken."""
    if sys.platform != "win32":
        return False
    ready, taken = threading.Event(), []

    def listen() -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, CTRL_ALT | NO_REPEAT, KEY_D):
            taken.append(True)
        ready.set()
        message = wintypes.MSG()
        while not taken and user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == HOTKEY_PRESSED:
                act()

    threading.Thread(target=listen, daemon=True).start()
    ready.wait(5)
    return not taken


class Bridge:
    """What the web page may ask of the app. Nothing else on the computer is reachable."""

    def __init__(self) -> None:
        # pywebview offers public attributes to the page, so these stay private.
        self._window: Any = None
        self._open: Callable[[str], None] = lambda task: None

    def come_back(self) -> None:
        """Show the small window, because Dubash has something to say."""
        if self._window:
            self._window.show()

    def rest(self) -> None:
        """Hide it. Dubash keeps working."""
        if self._window:
            self._window.hide()

    def details(self, task: str) -> None:
        """Open one request in full, in a window of its own."""
        if re.fullmatch(r"[\w-]+", task):
            self._open(task)


def only_one() -> bool:
    """False if Dubash already runs. Then its window is shown instead."""
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Windows lets go of the name when this app ends.
    kernel32.CreateMutexW(None, False, "DubashIsRunning")
    if ctypes.get_last_error() != ALREADY_EXISTS:
        return True
    user32 = ctypes.windll.user32
    if window := user32.FindWindowW(None, "Dubash"):
        user32.ShowWindow(window, 5)
        user32.SetForegroundWindow(window)
    return False


def starts_with_windows() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AT_START) as key:
            return bool(winreg.QueryValueEx(key, "Dubash")[0])
    except OSError:
        return False


def change_start() -> None:
    """Start with Windows, or stop doing so. Only the person's own click calls this."""
    import winreg

    wanted = not starts_with_windows()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AT_START) as key:
        if wanted:
            winreg.SetValueEx(key, "Dubash", 0, winreg.REG_SZ, f'"{sys.executable}" --quiet')
        else:
            winreg.DeleteValue(key, "Dubash")


def show_beside_clock(
    talk: Callable[[], None], open_all: Callable[[], None], end: Callable[[], None]
) -> Any:
    """The icon beside the clock, with its small menu."""
    import pystray
    from PIL import Image

    icon = pystray.Icon(
        "Dubash",
        Image.open(PROGRAM / "desktop" / "dubash.ico"),
        f"Dubash ({SHORTCUT})",
        pystray.Menu(
            pystray.MenuItem(f"Talk ({SHORTCUT})", lambda: talk(), default=True),
            pystray.MenuItem("Plan it yourself", lambda: open_all()),
            pystray.MenuItem(
                "Start with Windows",
                lambda: change_start(),
                checked=lambda item: starts_with_windows(),
            ),
            pystray.MenuItem("Quit", lambda: end()),
        ),
    )
    icon.run_detached()
    return icon


def main() -> int:
    if "--check" in sys.argv:
        # The build runs this, so that a broken app is never offered for download.
        address = start_server()
        with urllib.request.urlopen(address, timeout=5) as page:  # noqa: S310
            found = b"Dubash" in page.read()
        can_use_shortcut = on_shortcut(lambda: None)
        return 0 if found and (can_use_shortcut or sys.platform != "win32") else 1

    if not only_one():
        return 0

    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = BROWSER
    import webview

    ROOT.mkdir(parents=True, exist_ok=True)
    address = start_server() if get_settings().sarvam_api_key else WEBSITE
    bridge = Bridge()
    screen = webview.screens[0]
    small = webview.create_window(
        "Dubash",
        f"{address}/?app",
        js_api=bridge,
        width=WIDTH,
        height=min(HEIGHT, screen.height - 80),
        x=screen.width - WIDTH - EDGE,
        # The bar at the bottom of Windows is 48 high.
        y=max(0, screen.height - HEIGHT - 48 - EDGE),
        frameless=True,
        easy_drag=False,
        on_top=True,
        hidden="--quiet" in sys.argv,
        background_color="#FFC21A",
    )
    bridge._window = small
    leaving = threading.Event()

    def open_page(task: str = "plan") -> None:
        webview.create_window(
            "Dubash at work",
            f"{address}/#{task}",
            width=min(1180, int(screen.width * 0.9)),
            height=min(820, int(screen.height * 0.85)),
            min_size=(380, 480),
        )

    def talk() -> None:
        bridge.come_back()
        small.evaluate_js(START_SPEAKING)

    def on_closing() -> bool | None:
        # Alt+F4 only hides it. "Quit" beside the clock ends it.
        if leaving.is_set():
            return None
        threading.Thread(target=small.hide).start()
        return False

    def end() -> None:
        leaving.set()
        icon.stop()
        for window in list(webview.windows):
            window.destroy()

    bridge._open = open_page
    small.events.closing += on_closing
    icon = show_beside_clock(talk, open_page, end)
    on_shortcut(talk)
    # The profile is kept, so Windows asks about the microphone only once.
    webview.start(private_mode=False, storage_path=str(ROOT / "window"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
