"""Dubash as a Windows app: one window, one shortcut key, and it comes back with the offers.

With your own key in %APPDATA%\\Dubash\\.env it runs on this computer. Without one it uses the
public website. Press Ctrl+Alt+D anywhere to bring it up and start speaking.
"""

import ctypes
import socket
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from typing import Any

import uvicorn

from .config import ROOT, get_settings

WEBSITE = "https://dubash.onrender.com"
SHORTCUT = "Ctrl+Alt+D"
CTRL_ALT = 0x0001 | 0x0002
NO_REPEAT = 0x4000
KEY_D = 0x44
HOTKEY_PRESSED = 0x0312
START_SPEAKING = "document.getElementById('speak')?.click()"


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
    """What the web page may ask of the window. Nothing else on the computer is reachable."""

    def __init__(self) -> None:
        # pywebview offers public attributes to the page, so the window stays private.
        self._window: Any = None

    def come_back(self) -> None:
        """Show the window when the offers are in."""
        if self._window:
            self._window.restore()
            self._window.on_top = True
            self._window.on_top = False


def main() -> int:
    if "--check" in sys.argv:
        # The build runs this, so that a broken app is never offered for download.
        address = start_server()
        with urllib.request.urlopen(address, timeout=5) as page:  # noqa: S310
            found = b"Dubash" in page.read()
        can_use_shortcut = on_shortcut(lambda: None)
        return 0 if found and (can_use_shortcut or sys.platform != "win32") else 1

    import webview

    ROOT.mkdir(parents=True, exist_ok=True)
    address = start_server() if get_settings().sarvam_api_key else WEBSITE
    bridge = Bridge()
    screen = webview.screens[0]
    window = webview.create_window(
        "Dubash",
        address,
        js_api=bridge,
        width=min(1180, int(screen.width * 0.9)),
        height=min(820, int(screen.height * 0.85)),
        min_size=(380, 480),
    )
    bridge._window = window

    def come_and_listen() -> None:
        bridge.come_back()
        window.evaluate_js(START_SPEAKING)

    on_shortcut(come_and_listen)
    # The profile is kept, so Windows asks about the microphone only once.
    webview.start(private_mode=False, storage_path=str(ROOT / "window"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
