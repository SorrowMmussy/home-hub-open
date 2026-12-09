"""SplitMix64: a tiny, fully specified PRNG, so plans are identical on every platform."""

import hashlib

MASK = (1 << 64) - 1


class SplitMix64:
    def __init__(self, seed: int) -> None:
        self.state = seed & MASK

    def next(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
        return z ^ (z >> 31)

    def random(self) -> float:
        """Uniform in [0, 1) with 53 bits."""
        return (self.next() >> 11) / float(1 << 53)

    def randrange(self, n: int) -> int:
        return self.next() % n


def default_seed(user_id: int, week: str, version: int) -> int:
    """First 8 bytes of SHA-256("{user_id}:{week}:{version}"), kept to 63 bits (BigInt)."""
    digest = hashlib.sha256(f"{user_id}:{week}:{version}".encode()).digest()
    return int.from_bytes(digest[:8], "big") >> 1
