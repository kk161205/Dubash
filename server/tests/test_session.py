"""A whole live conversation, with Sarvam replaced by fakes. Nothing is paid."""

import asyncio
import io
import time
import wave
from datetime import date
from types import SimpleNamespace

import pytest
from test_suppliers import FakeLLM, thought

from dubash.clock import now, to_text
from dubash.conversations.notice import missed_notice
from dubash.credits import CreditGuard, NotConnected, VoiceDisabled
from dubash.scenarios import gives_notice
from dubash.suppliers.brain import SupplierBrain
from dubash.suppliers.cards import load_card
from dubash.voice_agents import session as module
from dubash.voice_agents.bridge import CHUNK
from dubash.voice_agents.session import VoiceNotSetUp, VoiceSession

SPEECH = b"\x07\x10" * (CHUNK // 2) * 5


class FakeSpeech:
    def __init__(self):
        self.said = []

    def speak(self, text, **options):
        self.said.append((text, options["language_code"]))
        output = io.BytesIO()
        with wave.open(output, "wb") as sound:
            sound.setnchannels(1)
            sound.setsampwidth(2)
            sound.setframerate(16000)
            sound.writeframes(SPEECH)
        return output.getvalue()

    def speak_live(self, text, **options):
        self.said.append((text, options["language_code"]))
        yield SPEECH[:3200]
        yield SPEECH[3200:]


def fake_agent(lines, then=None):
    """Says each line after the supplier has spoken, then waits, drops or acts."""

    class Agent:
        def __init__(self, *, api_key, config, audio_interface, transcript_callback):
            self.config, self.bridge, self.words = config, audio_interface, transcript_callback
            self.gone = asyncio.Event()
            self.heard = asyncio.Event()

        async def start(self):
            speaking = False

            async def from_supplier(audio, frames):
                nonlocal speaking
                if any(audio):
                    speaking = True
                elif speaking:
                    speaking = False
                    self.heard.set()

            await self.bridge.start(from_supplier)
            self.task = asyncio.create_task(self.speak())

        async def speak(self):
            for line in lines:
                await self.words(SimpleNamespace(role="bot", content=line))
                await self.bridge.output(SPEECH, 16000)
                await self.heard.wait()
                self.heard.clear()
            if then:
                then()
                self.gone.set()

        async def wait_for_connect(self, timeout):
            return True

        async def wait_for_disconnect(self):
            await self.gone.wait()

        async def stop(self):
            self.task.cancel()

        def get_interaction_id(self):
            return "20261225/abc"

    return Agent


@pytest.fixture
def ready(settings, db, monkeypatch):
    monkeypatch.setattr(module, "GOODBYE_SECONDS", 0.05)
    return settings.model_copy(
        update={
            "live_voice_enabled": True,
            "max_conversation_seconds": 10,
            "sarvam_org_id": "org",
            "sarvam_workspace_id": "space",
            "sarvam_app_id": "app",
            "sarvam_api_key": settings.tool_shared_secret,
        }
    )


@pytest.fixture
def make(ready, new_talk):
    def build(agent, *answers, config=ready, card="supplier_1"):
        talk = new_talk("Supplier 1")
        guard = CreditGuard(config.database_path, config)
        brain = SupplierBrain(load_card(card), FakeLLM(*answers), date(2026, 12, 25))
        speech = FakeSpeech()
        live = VoiceSession(config, guard, speech, brain, "someone", talk, make_agent=agent)
        return live, speech, guard, talk

    return build


def saved(db, talk):
    return db.execute("SELECT * FROM conversations WHERE id = ?", (talk,)).fetchone()


def test_a_conversation_is_held_and_saved(db, make, ready):
    live, speech, guard, talk = make(
        fake_agent(["Kya daam hai?", "Dhanyavaad"]),
        thought("जी, {price}"),
        thought("नमस्ते", goodbye=True),
    )
    asyncio.run(live.run())
    row = saved(db, talk)
    assert speech.said == [("जी, ₹720", "hi-IN"), ("नमस्ते", "hi-IN")]
    assert (row["state"], row["sarvam_interaction_id"]) == ("finished", "20261225/abc")
    turns = db.execute("SELECT speaker, heard_text FROM turns ORDER BY start_ms").fetchall()
    assert [tuple(turn) for turn in turns] == [
        ("dubash", "Kya daam hai?"),
        ("supplier", "जी, ₹720"),
        ("dubash", "Dhanyavaad"),
        ("supplier", "नमस्ते"),
    ]
    with wave.open(str(ready.data_path / row["recording_path"])) as sound:
        assert sound.getnchannels() == 2 and sound.getnframes() > 0
    assert guard.spent_today_paise() == 350


def test_dropped_line_keeps_the_partial_recording(db, make, ready):
    live, _, _, talk = make(fake_agent(["Hello"], then=lambda: None), thought("जी"), thought("जी"))
    asyncio.run(live.run())
    row = saved(db, talk)
    assert row["state"] == "interrupted"
    assert (ready.data_path / row["recording_path"]).exists()


def test_refused_recording_leaves_no_audio(db, make, ready):
    def refuse():
        db.execute("UPDATE conversations SET state = 'finished', outcome = 'recording_refused'")

    live, _, _, talk = make(fake_agent(["Hello"], then=refuse), thought("नहीं"), thought("जी"))
    asyncio.run(live.run())
    assert saved(db, talk)["recording_path"] is None
    assert list((ready.data_path / "recordings").iterdir()) == []
    assert db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0


class Greets(fake_agent([])):
    """Says its greeting, for which Sarvam sends no text."""

    seconds = 1

    async def speak(self):
        await self.bridge.output(SPEECH * (10 * self.seconds), 16000)


def test_greeting_without_text_is_filled_in(db, make, monkeypatch):
    monkeypatch.setattr(module, "WORDS_PER_SECOND", 30)
    live, _, _, _ = make(Greets, thought("नमस्ते", goodbye=True))
    asyncio.run(live.run())
    first = db.execute("SELECT heard_text FROM turns ORDER BY start_ms").fetchone()[0]
    assert first == live._greeting and gives_notice([first])


def cut_greeting(live):
    async def notice():
        while not live.bridge.supplier_speaking:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.3)
        live.bridge.interrupt()
        await asyncio.sleep(0.5)

    async def both():
        await asyncio.wait_for(asyncio.gather(live.run(), notice()), 12)

    asyncio.run(both())


def test_a_greeting_that_was_cut_off_does_not_count_as_heard(db, make, monkeypatch):
    """From a real talk: the whole greeting was saved, but the notice was never spoken."""
    monkeypatch.setattr(module, "CUT_IN_AFTER_MS", 200)
    monkeypatch.setattr(module, "notice_ms", lambda greeting: 0)
    monkeypatch.setattr(module, "notice_words", lambda greeting: [])
    live, _, _, talk = make(Greets, thought("नमस्ते", goodbye=True), card="test_cuts_opening")
    cut_greeting(live)
    first = db.execute("SELECT * FROM turns ORDER BY start_ms").fetchone()
    assert first["interrupted"] and first["heard_text"]
    assert not gives_notice([first["heard_text"]])
    assert missed_notice(db, talk)


def test_the_notice_is_heard_although_the_supplier_cuts_in(db, make, monkeypatch):
    class Agent(Greets):
        seconds = 3

    monkeypatch.setattr(module, "CUT_IN_AFTER_MS", 200)
    monkeypatch.setattr(module, "notice_ms", lambda greeting: 1500)
    live, _, _, talk = make(Agent, thought("नमस्ते", goodbye=True), card="test_cuts_opening")
    cut_greeting(live)
    first = db.execute("SELECT * FROM turns ORDER BY start_ms").fetchone()
    assert first["interrupted"] and 1500 <= first["end_ms"] - first["start_ms"] < 2500
    assert gives_notice([first["heard_text"]])
    assert not missed_notice(db, talk)


def test_a_sentence_dropped_for_a_tool_call_is_not_saved(db, make):
    class Agent(fake_agent([])):
        async def speak(self):
            await self.words(SimpleNamespace(role="bot", content="What is the price?"))
            await asyncio.sleep(0.01)
            db.execute(
                "INSERT INTO tool_requests"
                " (request_key, conversation_id, tool, reply, created_at)"
                " VALUES ('k', (SELECT id FROM conversations), 'record_offer', '{}', ?)",
                (to_text(now()),),
            )
            await asyncio.sleep(0.01)
            await self.words(SimpleNamespace(role="bot", content="Is 650 possible?"))
            await self.bridge.output(SPEECH, 16000)

    live, _, _, _ = make(Agent, thought("नमस्ते", goodbye=True))
    asyncio.run(live.run())
    assert (
        db.execute("SELECT text FROM turns ORDER BY start_ms").fetchone()[0] == "Is 650 possible?"
    )


def test_goodbye_is_saved_when_dubash_hangs_up(db, make):
    class Agent(fake_agent([])):
        async def speak(self):
            await self.words(SimpleNamespace(role="bot", content="Hello"))
            await self.bridge.output(SPEECH, 16000)
            await self.heard.wait()
            await self.words(SimpleNamespace(role="bot", content="Namaste ji"))
            await self.bridge.output(SPEECH * 3, 16000)
            self.gone.set()

    live, _, _, _ = make(Agent, thought("जी"))
    asyncio.run(live.run())
    last = db.execute("SELECT * FROM turns ORDER BY start_ms DESC").fetchone()
    assert (last["heard_text"], last["interrupted"]) == ("Namaste ji", 0)


def test_hello_after_real_quiet(make, ready, monkeypatch):
    monkeypatch.setattr(module, "NOBODY_SPOKE_MS", 300)
    live, speech, _, _ = make(
        fake_agent([]), config=ready.model_copy(update={"max_conversation_seconds": 1})
    )
    asyncio.run(live.run())
    assert ("Hello?", "en-IN") in speech.said


def test_time_limit_ends_the_conversation(db, make, ready):
    short = ready.model_copy(update={"max_conversation_seconds": 1})
    live, _, guard, talk = make(fake_agent([]), config=short)
    asyncio.run(live.run())
    assert saved(db, talk)["state"] == "finished"
    assert guard.spent_today_paise() == 350


def test_nothing_starts_when_voice_is_off_or_not_set_up(make, ready):
    agent = pytest.fail
    off = ready.model_copy(update={"live_voice_enabled": False})
    with pytest.raises(VoiceDisabled):
        asyncio.run(make(agent, config=off)[0].run())
    unready = ready.model_copy(update={"sarvam_app_id": None})
    with pytest.raises(VoiceNotSetUp, match="SARVAM_APP_ID"):
        asyncio.run(make(agent, config=unready)[0].run())


def interrupted_agent(notices: bool):
    """Speaks for a second after the supplier's first reply, and may notice a cut-in."""

    class Agent(fake_agent([])):
        async def speak(self):
            await self.words(SimpleNamespace(role="bot", content="Hello"))
            await self.bridge.output(SPEECH, 16000)
            await self.heard.wait()
            self.heard.clear()
            words = "one two three four five six seven eight nine ten"
            await self.words(SimpleNamespace(role="bot", content=words))
            await self.bridge.output(SPEECH * 10, 16000)
            await self.heard.wait()
            if notices:
                self.bridge.interrupt()
                await self.words(SimpleNamespace(role="bot", content="Fifty pieces"))
                await self.bridge.output(SPEECH, 16000)

    return Agent


def test_refused_key_costs_nothing(db, make):
    class Agent(fake_agent([])):
        async def start(self):
            raise Exception("Failed to get signed URL: 401")

        async def stop(self):
            pass

    live, _, guard, talk = make(Agent)
    with pytest.raises(NotConnected, match="SARVAM_VOICE_AGENTS_API_KEY"):
        asyncio.run(live.run())
    assert guard.spent_total_paise() == 0
    row = db.execute("SELECT state FROM conversations WHERE id = ?", (talk,)).fetchone()
    assert row["state"] == "interrupted"


def test_planned_interruption(db, make, monkeypatch):
    monkeypatch.setattr(module, "CUT_IN_AFTER_MS", 200)
    live, _, _, talk = make(
        interrupted_agent(notices=True),
        thought("जी"),
        thought("ठीक है", goodbye=True),
        card="supplier_3",
    )
    asyncio.run(live.run())
    turns = db.execute("SELECT * FROM turns ORDER BY start_ms").fetchall()
    assert [turn["speaker"] for turn in turns] == [
        "dubash",
        "supplier",
        "dubash",
        "supplier",
        "dubash",
        "supplier",
    ]
    cut_off, cut_in = turns[2], turns[3]
    assert cut_off["interrupted"] and 1 <= len(cut_off["heard_text"].split()) < 10
    assert cut_in["text"].startswith("रुकिए")
    assert cut_in["start_ms"] < cut_off["end_ms"]
    # The supplier's next thought follows from its own interruption.
    history = live._brain._llm.prompts[-1]
    assert [message["content"] for message in history[-3:]] == [
        cut_off["heard_text"],
        cut_in["text"],
        "Fifty pieces\n(Answer in Hindi.)",
    ]


def test_small_sound_that_dubash_ignores(db, make, monkeypatch):
    monkeypatch.setattr(module, "CUT_IN_AFTER_MS", 200)
    live, _, _, _ = make(
        interrupted_agent(notices=False),
        thought("जी"),
        thought("ठीक है", goodbye=True),
        card="test_small_sounds",
    )
    asyncio.run(live.run())
    turns = db.execute("SELECT * FROM turns ORDER BY start_ms").fetchall()
    assert not any(turn["interrupted"] for turn in turns)
    assert [turn["text"] for turn in turns if turn["speaker"] == "supplier"] == [
        "जी",
        "हम्म।",
        "ठीक है",
    ]


def test_a_pause_inside_a_sentence_is_not_the_end(db, make):
    """From a real talk: Dubash paused for half a second, and the supplier answered twice."""

    class Agent(fake_agent([])):
        async def speak(self):
            await self.words(SimpleNamespace(role="bot", content="That is a lot."))
            await self.bridge.output(SPEECH, 16000)
            await asyncio.sleep(0.62)
            await self.words(SimpleNamespace(role="bot", content="Is 650 possible?"))
            await self.bridge.output(SPEECH, 16000)

    live, speech, _, _ = make(
        Agent, thought("जल्दी"), thought("नमस्ते", goodbye=True), thought("नमस्ते", goodbye=True)
    )
    slow, answer = live._brain._llm.answer, 0.3

    def think(*args, **options):
        time.sleep(answer)
        return slow(*args, **options)

    live._brain._llm.answer = think
    asyncio.run(live.run())
    turns = db.execute("SELECT speaker, text FROM turns ORDER BY start_ms").fetchall()
    assert [tuple(turn) for turn in turns] == [
        ("dubash", "That is a lot. Is 650 possible?"),
        ("supplier", "नमस्ते"),
    ]
    heard = live._brain._llm.prompts[-1][-1]["content"]
    assert heard.startswith("That is a lot. Is 650 possible?")


def test_the_supplier_goes_away_and_comes_back(db, make):
    live, _, _, _ = make(
        fake_agent(["Hello", "What is the price?", "Sure"]),
        thought("जी"),
        thought("नमस्ते", goodbye=True),
        card="test_hold_on",
    )
    live._brain.card.behaviour.away.seconds = 1
    asyncio.run(live.run())
    turns = db.execute("SELECT speaker, start_ms, end_ms FROM turns ORDER BY start_ms").fetchall()
    assert [turn["speaker"] for turn in turns] == ["dubash", "supplier"] * 3
    assert turns[5]["start_ms"] - turns[3]["end_ms"] >= 1000
    heard = live._brain._llm.prompts[-1][-1]["content"]
    assert heard.startswith("Sure")
