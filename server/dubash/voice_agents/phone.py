"""Makes the practice supplier sound like someone on a phone in a shop.

A real call has a narrow sound and noise behind it, and clean speech would hide problems.
"""

import math
import random
from array import array

SAMPLE_RATE = 16000
# A phone call carries little below and above these.
LOW_HZ, HIGH_HZ = 300, 3400
# How loud the shop is. Clear speech peaks at about 10,000.
SHOP_NOISE = 220
NOISE_SECONDS = 4
LIMIT = 32767


class Filter:
    """One second-order filter that remembers its state between pieces of sound."""

    def __init__(self, hertz: int, *, keeps_low: bool) -> None:
        angle = 2 * math.pi * hertz / SAMPLE_RATE
        cosine, alpha = math.cos(angle), math.sin(angle) / math.sqrt(2)
        whole = 1 + alpha
        edge = (1 - cosine if keeps_low else 1 + cosine) / 2 / whole
        self._b0, self._b1 = edge, (2 if keeps_low else -2) * edge
        self._a1, self._a2 = -2 * cosine / whole, (1 - alpha) / whole
        self._z1 = self._z2 = 0.0

    def __call__(self, sample: float) -> float:
        out = self._b0 * sample + self._z1
        self._z1 = self._b1 * sample - self._a1 * out + self._z2
        self._z2 = self._b0 * sample - self._a2 * out
        return out


def shop_noise(seed: int = 7) -> list[float]:
    """A few seconds of low rumble that swells and fades. It is repeated."""
    chance, level, noise = random.Random(seed), 0.0, []  # noqa: S311
    count = SAMPLE_RATE * NOISE_SECONDS
    for index in range(count):
        level = 0.9 * level + chance.gauss(0, 1)
        swell = 1 + 0.5 * math.sin(2 * math.pi * index / count)
        noise.append(level * swell)
    average = math.sqrt(sum(sample * sample for sample in noise) / count)
    return [sample * SHOP_NOISE / average for sample in noise]


class PhoneLine:
    def __init__(self) -> None:
        self._filters = [
            Filter(LOW_HZ, keeps_low=False),
            Filter(HIGH_HZ, keeps_low=True),
        ]
        self._noise = shop_noise()
        self._at = 0

    def __call__(self, sound: bytes) -> bytes:
        """The same sound as the other side of the call would hear it."""
        samples = array("h", sound)
        for index, sample in enumerate(samples):
            value = sample + self._noise[self._at]
            self._at = (self._at + 1) % len(self._noise)
            for narrow in self._filters:
                value = narrow(value)
            samples[index] = max(-LIMIT, min(LIMIT, round(value)))
        return samples.tobytes()
