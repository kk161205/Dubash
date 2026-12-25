"""The phone sound that makes practice harder."""

import asyncio
import math
from array import array

from dubash.voice_agents.bridge import CHUNK, SAMPLE_RATE, AudioBridge
from dubash.voice_agents.phone import PhoneLine


def level(sound: bytes) -> float:
    samples = array("h", sound)
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


def tone(hertz: int) -> bytes:
    return array(
        "h",
        (
            round(8000 * math.sin(2 * math.pi * hertz * index / SAMPLE_RATE))
            for index in range(SAMPLE_RATE // 2)
        ),
    ).tobytes()


def test_a_phone_keeps_speech_and_loses_very_low_and_high_sound():
    assert level(PhoneLine()(tone(1000))) > 5000
    assert level(PhoneLine()(tone(60))) < 500
    assert level(PhoneLine()(tone(7000))) < 1200


def test_shop_noise_is_there_but_much_quieter_than_speech():
    silence = PhoneLine()(bytes(SAMPLE_RATE * 2))
    assert 20 < level(silence) < 250


def test_noise_is_sent_but_does_not_count_as_speech(tmp_path):
    sent = []

    async def send(sound, frames):
        sent.append(sound)

    async def go():
        bridge = AudioBridge(tmp_path / "call.wav", phone=PhoneLine())
        bridge.open(send)
        for _ in range(50):
            await bridge.tick()
        assert bridge.quiet_for_ms == 1000

    asyncio.run(go())
    assert {len(sound) for sound in sent} == {CHUNK} and any(map(any, sent))
