"""Hostile watch files never crash the reader.

Hypothesis with ``derandomize=True``. Whatever the bytes are, ``read_upload`` either refuses
with one of our own codes or returns an :class:`Activity` whose every number is inside its
range: a valid header followed by random bytes, flipped bytes in a valid file, a file cut
anywhere, messages of the kinds the reader takes with fields of random numbers, types and
values, and the same done to a zip.
"""

import struct
from datetime import datetime

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from homehub_fitness.engine import device as dev
from homehub_fitness.engine.device import Activity
from homehub_fitness.services import devices
from homehub_fitness.services.devices import FitRefused, read_upload
from tests import fit_builder as fb

PROPS = settings(
    max_examples=200,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
START = datetime(2026, 11, 30, 16, 0)
VALID = fb.strength(START, positions=(652_000_000, 301_000_000), record_every_s=60)
VALID_ZIP = fb.zipped(("1_ACTIVITY.fit", VALID))
# message kinds the reader takes, kinds it lets go by, kinds with costly fields, an unknown one
NUMBERS = (0, 12, 18, 23, 216, 225, 19, 20, 21, 34, 132, 206, 207, 372, 0xFF00)
BASES = (
    (0x00, 1), (0x01, 1), (0x02, 1), (0x83, 2), (0x84, 2), (0x85, 4), (0x86, 4), (0x07, 1),
    (0x88, 4), (0x89, 8), (0x0A, 1), (0x8B, 2), (0x8C, 4), (0x0D, 1), (0x8E, 8), (0x8F, 8),
    (0x90, 8), (0x55, 1),
)  # fmt: skip


def within_limits(a: Activity) -> None:
    assert a.sport in dev.SPORT_WORDS
    assert a.started_at.tzinfo is None and 2010 <= a.started_at.year <= 2100
    assert 1 <= a.duration_s <= devices.MAX_DURATION_S
    assert 1 <= a.elapsed_s <= devices.MAX_DURATION_S
    assert a.moving_s is None or 1 <= a.moving_s <= a.elapsed_s
    for rate in (a.avg_hr, a.max_hr):
        assert rate is None or 25 <= rate <= 250
    assert a.kcal is None or 1 <= a.kcal <= 30_000
    for effect in (a.aerobic_te, a.anaerobic_te):
        assert effect is None or 0 < effect <= 5
    assert a.load is None or 1 <= a.load <= 5000
    assert a.zones is None or (
        len(a.zones) == 5 and all(0 <= z <= 2 * devices.MAX_DURATION_S for z in a.zones)
    )
    assert len(a.sets) <= devices.MAX_SETS
    for s in a.sets:
        assert s.kind in ("active", "rest") and s.start_s >= 0 and 0 <= s.duration_s <= 4 * 3600
        assert s.reps is None or 0 <= s.reps <= 1000
        assert s.weight_kg is None or 0 < s.weight_kg <= 1000
    assert a.device is None or (len(a.device) <= 40 and a.device.isascii())


def outcome(data: bytes) -> str:
    """Read one file: the refusal's code, or ``ok`` for an activity inside its limits."""
    try:
        activity, digest = read_upload(data)
    except FitRefused as exc:
        assert exc.reason in devices.REFUSALS and str(exc) == exc.reason
        return exc.reason
    within_limits(activity)
    assert len(digest) == 64
    return "ok"


@st.composite
def messages(draw: st.DrawFn) -> bytes:
    """A well-formed FIT body: definitions of random fields, then rows of random bytes."""
    body = bytearray()
    for _ in range(draw(st.integers(1, 6))):
        number = draw(st.sampled_from(NUMBERS))
        local = draw(st.integers(0, 3))
        fields = draw(
            st.lists(
                st.tuples(st.integers(0, 255), st.sampled_from(BASES), st.integers(1, 4)),
                min_size=1,
                max_size=12,
            )
        )
        big_endian = draw(st.booleans())
        body += struct.pack("<BBB", 0x40 | local, 0, int(big_endian))
        body += struct.pack(">HB" if big_endian else "<HB", number, len(fields))
        width = 0
        for def_num, (type_byte, size), count in fields:
            body += bytes([def_num, size * count, type_byte])
            width += size * count
        for _ in range(draw(st.integers(1, 3))):
            body += bytes([local]) + draw(st.binary(min_size=width, max_size=width))
    return bytes(body)


def flipped(data: bytes, flips: list[tuple[int, int]]) -> bytes:
    out = bytearray(data)
    for position, mask in flips:
        out[position % len(out)] ^= mask
    return bytes(out)


FLIPS = st.lists(st.tuples(st.integers(0, 10**6), st.integers(1, 255)), min_size=1, max_size=8)


@PROPS
@given(body=st.binary(max_size=1500), flips=FLIPS, cut=st.integers(0, 10**6), rows=messages())
def test_hostile_files_never_crash(
    body: bytes, flips: list[tuple[int, int]], cut: int, rows: bytes
) -> None:
    # a valid header followed by random bytes (with and without the end mark)
    outcome(fb.wrap(body))
    outcome(fb.header(len(body)) + body)
    outcome(fb.header(len(body) + 400) + body)  # a header that promises more than there is
    outcome(body)  # and no header at all
    # flipped bytes in a valid file, and the file cut anywhere
    outcome(flipped(VALID, flips))
    outcome(VALID[: cut % len(VALID)])
    # the reader's own kinds of message with random fields, types and values
    outcome(fb.wrap(rows))
    outcome(fb.wrap(rows + VALID[14:-2]))  # ... in front of a real activity
    # the same for a zip
    outcome(flipped(VALID_ZIP, flips))
    outcome(VALID_ZIP[: cut % len(VALID_ZIP)])
    outcome(b"PK\x03\x04" + body)


def test_the_property_can_tell_good_from_bad() -> None:
    """The checks above are not empty: the valid file is an activity, a cut one is refused."""
    assert outcome(VALID) == "ok" and outcome(VALID_ZIP) == "ok"
    assert outcome(VALID[:100]) == "damaged" and outcome(VALID_ZIP[:100]) == "bad_zip"
    assert outcome(fb.wrap(b"")) == "no_session"


# The fields the reader takes (the FIT profile's numbers), so a session or set Hypothesis builds
# is one the reader really looks at: the plain random fields above almost never are (a
# float64 elapsed time of 1e300 was an OverflowError once). By message: field numbers.
READ_FIELDS = {
    fb.SESSION: (2, 5, 6, 7, 8, 9, 11, 16, 17, 24, 59, 137, 168, 253),
    fb.SET: (0, 1, 3, 4, 5, 254),
    fb.TIME_IN_ZONE: (0, 1, 2, 3),
}
WIDE = ((0x86, 4), (0x85, 4), (0x88, 4), (0x89, 8), (0x8E, 8), (0x8F, 8), (0x84, 2), (0x02, 1))


@st.composite
def read_messages(draw: st.DrawFn) -> bytes:
    """An activity's file id, then sessions, sets and zones made only of the fields the reader
    takes (a session always has its end and its two times, the start only sometimes), each
    of a random wide type (64-bit, float) and random bytes: NaN, infinities, huge values."""
    body = bytearray()
    # an activity's file id (type 4), so the reader goes on to the numbers
    body += struct.pack("<BBBHB", 0x40, 0, 0, fb.FILE_ID, 1) + bytes([0, 1, 0x00]) + b"\x00\x04"
    more = st.lists(st.sampled_from([fb.SESSION, fb.SET, fb.TIME_IN_ZONE]), min_size=1, max_size=4)
    kinds = draw(more)
    for local, number in enumerate(kinds, start=1):
        local %= 4
        nums = draw(st.lists(st.sampled_from(READ_FIELDS[number]), min_size=1, unique=True))
        if number == fb.SESSION:  # its end and its times are what the dates are made from
            nums = [n for n in nums if n not in (253, 7, 8)] + [253, 7, 8]
        types = [draw(st.sampled_from(WIDE)) for _ in nums]
        body += struct.pack("<BBBHB", 0x40 | local, 0, 0, number, len(nums))
        for num, (type_byte, size) in zip(nums, types, strict=True):
            body += bytes([num, size, type_byte])
        values = b"".join(draw(st.binary(min_size=size, max_size=size)) for _, size in types)
        body += bytes([local]) + values
    return bytes(body)


@PROPS
@given(rows=read_messages())
def test_the_fields_the_reader_takes_never_crash_it(rows: bytes) -> None:
    outcome(fb.wrap(rows))
    outcome(fb.zipped(("a.fit", fb.wrap(rows))))
