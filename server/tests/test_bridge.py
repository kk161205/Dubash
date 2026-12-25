"""The audio link, with a clock the test controls."""

import asyncio
import wave

import pytest

from dubash.voice_agents.bridge import CHUNK, SILENCE, AudioBridge, Utterance, heard_words


def tone(ticks: int, value: int = 1) -> bytes:
    return bytes([value, 16]) * (CHUNK // 2) * ticks


@pytest.fixture
def line(tmp_path):
    class Line:
        sent: list[bytes] = []
        finished: list[Utterance] = []
        path = tmp_path / "call.wav"

        def __init__(self):
            self.sent, self.finished = [], []
            self.bridge = AudioBridge(self.path, on_finished=self.finished.append)

            async def send(audio, frames):
                assert frames == 320
                self.sent.append(audio)

            self.bridge.open(send)

        async def ticks(self, count):
            for _ in range(count):
                await self.bridge.tick()

    return Line()


def test_silence_is_sent_when_the_supplier_is_quiet(line):
    asyncio.run(line.ticks(3))
    assert line.sent == [SILENCE] * 3


def test_supplier_sound_arrives_in_order(line):
    line.bridge.say(tone(2) + b"\x02\x10")
    asyncio.run(line.ticks(4))
    assert line.sent == [tone(1), tone(1), b"\x02\x10".ljust(CHUNK, b"\0"), SILENCE]


def test_speech_ends_when_it_was_played_not_when_it_arrived(line):
    async def go():
        await line.bridge.output(tone(50), 16000)
        await line.ticks(50)
        assert line.finished == []
        await line.ticks(20)

    asyncio.run(go())
    (utterance,) = line.finished
    assert (utterance.start_ms, utterance.end_ms, utterance.interrupted) == (0, 1000, False)


def test_interruption_drops_unplayed_sound(line):
    async def go():
        await line.bridge.output(tone(100), 16000)
        await line.ticks(25)
        line.bridge.interrupt()
        assert not line.bridge.dubash_speaking
        await line.ticks(30)

    asyncio.run(go())
    (utterance,) = line.finished
    assert utterance.interrupted and utterance.end_ms == 500
    assert heard_words("one two three four five six seven eight", utterance) == "one two"


@pytest.mark.parametrize("on_purpose", [False, True])
def test_supplier_gives_way_unless_it_interrupts_on_purpose(line, on_purpose):
    async def go():
        spoken = line.bridge.say(tone(10), on_purpose=on_purpose)
        await line.ticks(5)
        await line.bridge.output(tone(3), 16000)
        await line.ticks(10)
        return spoken

    spoken = asyncio.run(go())
    assert spoken.cut is not on_purpose
    assert spoken.end_ms == (200 if on_purpose else 100)
    assert heard_words("a b c d", spoken) == ("a b c d" if on_purpose else "a b")


def test_recording_keeps_the_two_sides_apart(line):
    async def go():
        await line.bridge.output(tone(2, 5), 16000)
        line.bridge.say(tone(1, 9))
        await line.ticks(3)
        await line.bridge.stop()
        await line.bridge.stop()

    asyncio.run(go())
    with wave.open(str(line.path)) as sound:
        assert (sound.getnchannels(), sound.getframerate(), sound.getnframes()) == (2, 16000, 960)
        frames = sound.readframes(960)
    assert frames[:4] == b"\x05\x10\x09\x10"
    assert frames[320 * 4 : 320 * 4 + 4] == b"\x05\x10\x00\x00"
    assert frames[-4:] == bytes(4)


def test_sound_at_another_rate_is_measured_but_not_played(line, caplog):
    async def go():
        await line.bridge.output(SILENCE, 8000)
        await line.bridge.output(tone(1, 127) + b"\x00\x7f", 8000)
        assert not line.bridge.dubash_speaking
        await line.bridge.stop()

    asyncio.run(go())
    assert "8000 Hz" in caplog.text
    assert "pieces=2, sound_ms=80, loud_ms=40, loud_while_speaking_ms=0" in caplog.text


def test_supplier_sentence_cut_by_the_end_is_not_saved_as_heard(line):
    async def go():
        spoken = line.bridge.say(tone(10))
        await line.ticks(5)
        await line.bridge.stop()
        return spoken

    assert heard_words("a b c d", asyncio.run(go())) == "a b"


def loud(ticks: int) -> bytes:
    return b"\x00\x10" * (CHUNK // 2) * ticks


def test_dubash_gives_way_before_sarvam_notices(line):
    async def go():
        await line.bridge.output(loud(200), 16000)
        await line.ticks(50)
        line.bridge.say(loud(100), on_purpose=True)
        await line.ticks(30)
        assert not line.bridge.dubash_speaking
        await line.bridge.output(loud(5), 16000)  # late pieces of the same sentence
        assert not line.bridge.dubash_speaking
        line.bridge.interrupt()
        await line.bridge.output(loud(5), 16000)  # the new answer
        assert line.bridge.dubash_speaking

    asyncio.run(go())
    assert (line.finished[0].end_ms, line.finished[0].interrupted) == (1600, True)


def test_dubash_may_speak_again_if_sarvam_never_reports_it(line):
    async def go():
        await line.bridge.output(loud(200), 16000)
        line.bridge.say(loud(40), on_purpose=True)
        await line.ticks(80)
        await line.bridge.output(loud(1), 16000)
        assert not line.bridge.dubash_speaking
        await line.ticks(15)
        await line.bridge.output(loud(1), 16000)
        assert line.bridge.dubash_speaking

    asyncio.run(go())


def test_the_notice_is_played_to_its_end(line):
    """The supplier speaks over the first words, and Sarvam sends a new answer at once."""

    async def go():
        line.bridge.must_play_ms = 2000
        await line.bridge.output(loud(200), 16000)
        await line.ticks(20)
        line.bridge.say(loud(50), on_purpose=True)
        await line.ticks(40)
        assert line.bridge.dubash_speaking
        line.bridge.interrupt()
        await line.bridge.output(loud(10), 16000)
        await line.ticks(39)
        assert line.finished == []
        await line.ticks(40)

    asyncio.run(go())
    notice, answer = line.finished
    assert (notice.end_ms, notice.interrupted, notice.replaced) == (2000, True, True)
    assert (answer.start_ms, answer.end_ms, answer.interrupted) == (2000, 2200, False)


def test_after_the_notice_dubash_gives_way(line):
    async def go():
        line.bridge.must_play_ms = 1000
        await line.bridge.output(loud(200), 16000)
        line.bridge.say(loud(100), on_purpose=True)
        await line.ticks(60)

    asyncio.run(go())
    assert (line.finished[0].end_ms, line.finished[0].replaced) == (1000, False)


def test_short_haan_does_not_stop_dubash(line):
    async def go():
        await line.bridge.output(loud(200), 16000)
        line.bridge.say(loud(25), on_purpose=True)
        await line.ticks(60)
        assert line.bridge.dubash_speaking

    asyncio.run(go())


def test_time_limits_the_words_that_were_heard():
    repeated = Utterance(0, 2000, played_bytes=64000, received_bytes=64000, interrupted=True)
    assert len(heard_words("word " * 60, repeated).split()) == 7


def test_silence_at_the_end_of_dubashs_sound_counts_as_quiet(line):
    async def go():
        await line.bridge.output(tone(10) + SILENCE * 25, 16000)
        await line.ticks(30)
        assert not line.bridge.dubash_speaking
        await line.bridge.output(SILENCE, 16000)
        assert not line.bridge.dubash_speaking

    asyncio.run(go())
    assert [utterance.end_ms for utterance in line.finished] == [200]


def test_a_pause_inside_a_sentence_does_not_end_it(line):
    async def go():
        await line.bridge.output(tone(10) + SILENCE * 40 + tone(10), 16000)
        await line.ticks(55)

    asyncio.run(go())
    assert line.finished == []


def test_supplier_sound_that_arrives_in_pieces(line):
    async def go():
        spoken = line.bridge.say(tone(2), more=True)
        await line.ticks(4)  # the next piece is late
        assert line.bridge.supplier_speaking
        line.bridge.add(spoken, tone(2))
        line.bridge.end(spoken)
        await line.ticks(2)
        assert not line.bridge.supplier_speaking
        return spoken

    spoken = asyncio.run(go())
    assert (spoken.played_bytes, spoken.total_bytes, spoken.cut) == (4 * CHUNK, 4 * CHUNK, False)


def test_quiet_counts_from_the_last_sound(line):
    async def go():
        line.bridge.say(tone(10))
        await line.ticks(5)
        assert line.bridge.quiet_for_ms == 0
        await line.ticks(8)
        assert line.bridge.quiet_for_ms == 60

    asyncio.run(go())


def test_replaced_sentence_is_marked_as_cut(line):
    first = line.bridge.say(tone(10))
    line.bridge.say(tone(1))
    assert first.cut


def test_dubash_is_still_heard_after_the_line_closes(tmp_path):
    async def go():
        bridge = AudioBridge(tmp_path / "closed.wav")

        async def send(audio, frames):
            raise ConnectionError("closed")

        bridge.open(send)
        await bridge.output(tone(2), 16000)
        for _ in range(3):
            await bridge.tick()
        return bridge.position_ms

    assert asyncio.run(go()) == 60


def test_real_clock_keeps_time(tmp_path):
    async def go():
        bridge = AudioBridge(tmp_path / "clock.wav")
        sent = []

        async def send(audio, frames):
            sent.append(audio)
            if len(sent) == 5:
                await asyncio.sleep(0.1)  # a slow moment must not make the line drift

        await bridge.start(send)
        await asyncio.sleep(0.5)
        await bridge.stop()
        return len(sent)

    assert 20 <= asyncio.run(go()) <= 26
