"""A person plays the supplier. The buyer's limit must stay hidden until the end."""

# ruff: noqa: F401, F811 (`web` is a fixture)

import time

from test_tasks import web

from dubash.suppliers.person import ROUNDS


def wait_for_turn(web, task):
    for _ in range(200):
        shown = web.get(f"/api/tasks/{task}").json()
        talk = shown["conversations"][0]
        if talk["waits_for_you"] or shown["state"] != "Talking":
            return shown, talk
        time.sleep(0.02)
    raise AssertionError("Dubash never waited for the person")


def test_a_person_can_bargain_with_dubash(web, db):
    task = web.post("/api/game", json={}).json()["id"]
    limits = {one.limit_paise for one in ROUNDS}
    said = []
    for words in ("जी, बोलिए", "₹680, यह आख़िरी दाम है", "हाँ, सही है", "नमस्ते"):
        shown, talk = wait_for_turn(web, task)
        if shown["state"] != "Talking":
            break
        assert shown["max_price_paise"] is None and shown["game"]["cost_paise"] not in limits
        said.append(words)
        reply = web.post(f"/api/conversations/{talk['id']}/say", json={"text": words})
        assert reply.status_code == 200
    web.manager.wait(task)
    shown = web.get(f"/api/tasks/{task}").json()
    assert shown["max_price_paise"] in limits
    heard = [
        t["heard_text"] for t in shown["conversations"][0]["turns"] if t["speaker"] != "dubash"
    ]
    assert heard == said and len(said) >= 2
    offer = shown["good_offers"]
    if offer:
        # It was only a game, so there is no deal to approve.
        assert web.post(f"/api/offers/{offer[0]}/approve", json={}).status_code == 409


def test_answers_only_when_dubash_waits(web):
    assert web.post("/api/conversations/none/say", json={"text": "hi"}).status_code == 409


def test_a_player_who_leaves_frees_the_line(web, monkeypatch):
    monkeypatch.setattr("dubash.suppliers.person.PersonBrain.__init__.__defaults__", (0.3,))
    task = web.post("/api/game", json={}).json()["id"]
    web.manager.wait(task)
    shown = web.get(f"/api/tasks/{task}").json()
    assert shown["state"] == "NoGoodOffer"
    assert "hung up" in shown["conversations"][0]["problem"]
