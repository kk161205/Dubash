"""The Windows app's server, the website's own visits, and prices that nobody said."""

import json
import threading
import urllib.request
from types import SimpleNamespace

import pytest

from dubash import desktop, main
from dubash.conversations.text import big_numbers
from dubash.keep_awake import KeepAwake


def test_the_app_runs_its_own_server_on_this_computer_only(monkeypatch, settings):
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    address = desktop.start_server()
    assert address.startswith("http://127.0.0.1:")
    with urllib.request.urlopen(f"{address}/api/health", timeout=5) as reply:  # noqa: S310
        assert json.load(reply)["public_demo"] is False


def test_the_page_can_only_bring_the_window_back():
    bridge = desktop.Bridge()
    bridge.come_back()
    done = []
    bridge._window = SimpleNamespace(restore=lambda: done.append("restore"), on_top=False)
    bridge.come_back()
    assert done == ["restore"] and bridge._window.on_top is False
    assert [name for name in dir(bridge) if not name.startswith("_")] == ["come_back"]


def test_the_website_visits_itself_even_after_a_failure():
    visits, enough = [], threading.Event()

    def visit(address):
        visits.append(address)
        if len(visits) == 2:
            enough.set()
        raise OSError

    awake = KeepAwake("https://dubash.example", 0.01, visit)
    assert enough.wait(5)
    awake.close()
    KeepAwake(None, 0.01, lambda address: pytest.fail("There is no address"))


def test_prices_in_a_sentence_are_found():
    assert big_numbers("₹34,000 for 50, 680 each by 30 December") == {"34000", "680"}
    assert big_numbers("साढ़े छह सौ") == {"650"}
