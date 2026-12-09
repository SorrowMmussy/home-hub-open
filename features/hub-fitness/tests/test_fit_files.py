"""Reading a watch's FIT file.

Every file is built by ``tests/fit_builder.py`` from made-up numbers: no real activity file is
in the repo. The reader keeps totals, zones and set times and nothing else; a broken, hostile
or huge file is refused with a code of our own, never with the parser's words.
"""

import struct
import zipfile
from dataclasses import asdict
from datetime import datetime
from typing import Any

import pytest

from homehub_fitness.engine import device as dev
from homehub_fitness.services import devices
from homehub_fitness.services.devices import FitRefused, read_fit, read_upload, unzip
from tests import fit_builder as fb

START = datetime(2026, 11, 30, 16, 0)  # naive UTC
LAT, LONG = 652_000_000, 301_000_000  # semicircles; made up


def refused(data: bytes) -> str:
    with pytest.raises(FitRefused) as caught:
        read_upload(data)
    exc = caught.value  # the parser's own error, if there was one, is not shown with it
    assert exc.__cause__ is None and (exc.__context__ is None or exc.__suppress_context__)
    assert str(caught.value) == caught.value.reason  # a code, never the parser's text
    assert caught.value.reason in devices.REFUSALS and caught.value.message
    return caught.value.reason


def test_strength_file_gives_sets_rest_and_zones() -> None:
    a = read_fit(fb.strength(START))
    assert (a.sport, a.started_at, a.duration_s, a.elapsed_s) == ("strength", START, 825, 825)
    assert (a.avg_hr, a.max_hr, a.kcal) == (118, 156, 310)
    assert (a.aerobic_te, a.anaerobic_te, a.load) == (2.4, 1.1, 62)
    assert a.zones == fb.ZONES  # zones 1 to 5: the 45 s under zone 1 are in no zone
    assert a.device == "Garmin Forerunner 265"
    active = [s for s in a.sets if s.kind == "active"]
    assert a.sets_n == len(active) == 4 and len(a.sets) == 7  # three rests between them
    assert [(s.start_s, s.duration_s, s.reps, s.weight_kg) for s in active] == [
        (300, 42, 8, 60.0), (462, 40, 8, 60.0), (652, 45, 7, 60.0), (787, 38, 10, None),
    ]  # fmt: skip
    assert dev.rests(a.sets) == [120, 150, 90]
    assert dev.rest_stats(a.sets, [120, 120, 120]) == (120, 120)
    assert all(s.reps is None and s.weight_kg is None for s in a.sets if s.kind == "rest")


def test_an_older_watch_without_set_start_times() -> None:
    """A watch may write no ``start_time`` on a set. Its own timestamp (the set's end)
    minus its duration gives the same spans."""
    assert (
        read_fit(fb.strength(START, set_start_times=False)).sets
        == read_fit(fb.strength(START)).sets
    )


def test_missing_numbers_stay_empty() -> None:
    a = read_fit(
        fb.strength(
            START,
            avg_hr=None,
            max_hr=None,
            kcal=None,
            aerobic_te=None,
            anaerobic_te=None,
            load=None,
            zones=None,
            sets=(),
        )
    )
    assert (a.avg_hr, a.max_hr, a.kcal, a.zones, a.aerobic_te, a.anaerobic_te, a.load) == (
        None, None, None, None, None, None, None,
    )  # fmt: skip
    assert a.sets == () and a.sets_n == 0 and a.duration_s == 300


def test_a_run_is_read_without_its_route() -> None:
    a = read_fit(fb.run(START, minutes=30))
    assert (a.sport, a.duration_s, a.sets) == ("run", 1800, ())


def _everything(value: Any) -> list[Any]:
    """Every number, text and list inside a value, however deep."""
    if isinstance(value, dict):
        return [x for v in value.values() for x in _everything(v)] + [value]
    if isinstance(value, list | tuple):
        return [x for v in value for x in _everything(v)] + [value]
    return [value]


def test_positions_are_never_kept() -> None:
    """A file with a position in every record, the lap and the session (start and the corners
    of the map): the object the reader returns holds no coordinate and nothing per second."""
    data = fb.strength(START, positions=(LAT, LONG), record_every_s=1)
    assert struct.pack("<i", LAT) in data and struct.pack("<i", LONG + 900) in data  # they are in
    a = read_fit(data)
    inside = _everything(asdict(a))
    numbers = [x for x in inside if isinstance(x, int | float) and not isinstance(x, bool)]
    assert numbers and all(abs(n) < 100_000 for n in numbers)  # a semicircle is 9 digits
    degrees = (LAT * 180 / 2**31, LONG * 180 / 2**31)
    assert not [n for n in numbers for d in degrees if abs(n - d) < 1.0]
    lists = [x for x in inside if isinstance(x, list | tuple)]
    assert max(len(x) for x in lists) <= max(len(a.sets), 5)  # 825 records: none of them here
    assert set(asdict(a)) == {
        "sport", "started_at", "duration_s", "elapsed_s", "moving_s", "avg_hr", "max_hr",
        "kcal", "zones", "aerobic_te", "anaerobic_te", "load", "sets", "device",
    }  # fmt: skip


def test_a_record_message_is_never_looked_at(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the six kinds of message are read; of a ``record`` not one field is asked for."""
    import fitdecode

    asked: list[tuple[str, str]] = []
    real = fitdecode.FitDataMessage.get_value

    def spy(self: Any, name: Any, **kw: Any) -> Any:
        asked.append((self.name, str(name)))
        return real(self, name, **kw)

    monkeypatch.setattr(fitdecode.FitDataMessage, "get_value", spy)
    read_fit(fb.strength(START, positions=(LAT, LONG)))
    kinds = {kind for kind, _ in asked}
    assert kinds == {"file_id", "device_info", "sport", "session", "set", "time_in_zone"}
    fields = {name for _, name in asked}
    assert not [f for f in fields if "position" in f or "lat" in f or "long" in f]
    assert "product_name" not in fields and "name" not in fields and "descriptor" not in fields


def test_device_name_comes_from_our_table() -> None:
    """The file's own product name is free text (here: hostile). The name kept is ours, from
    the product number, or nothing."""
    evil = "<b>Evil</b> watch'); DROP TABLE x;--"
    a = read_fit(fb.strength(START, product_name=evil))
    assert a.device == "Garmin Forerunner 265" and evil not in repr(a)
    a = read_fit(fb.strength(START, product=fb.FENIX7, product_name=evil))
    assert a.device == "Garmin Fenix 7"
    a = read_fit(fb.strength(START, product=64_000, product_name=evil, sport_name=evil))
    assert a.device == "Garmin device" and evil not in repr(a) and a.sport == "strength"
    a = read_fit(fb.strength(START, manufacturer=9_999, product_name=evil))
    assert a.device is None


def test_not_a_fit_file_is_refused() -> None:
    good = fb.strength(START)
    assert refused(b"") == "not_fit"
    assert refused(b"hello, I am a text file, not a watch") == "not_fit"
    assert refused(b"\xff\xd8\xff\xe0" + b"\x00" * 64) == "not_fit"  # a JPEG's first bytes
    assert refused(good[:8] + b"XFIT" + good[12:]) == "not_fit"
    assert refused(good[:13]) == "not_fit"  # shorter than a header
    assert refused(good[:200]) == "damaged"  # cut off
    assert refused(good[:-2]) == "damaged"  # the end mark is missing
    assert refused(fb.header(0) + b"\x00\x00") == "no_session"  # a FIT file with nothing in it
    assert refused(b"\x00" * (devices.MAX_BYTES + 1)) == "too_big"
    assert refused(good + b"\x00" * devices.MAX_BYTES) == "too_big"


def test_a_file_without_a_finished_activity_is_refused() -> None:
    workout = fb.Fit().message(fb.FILE_ID, [(0, "enum", 5), (1, "uint16", fb.GARMIN)])
    workout.message(26, [(4, "enum", fb.TRAINING), (6, "uint16", 3)])  # a planned workout
    assert refused(workout.build()) == "no_session"
    # a session inside a file that says it is something else than an activity
    odd = fb.Fit().message(fb.FILE_ID, [(0, "enum", 2), (1, "uint16", fb.GARMIN)])
    t0 = fb.fit_time(START)
    odd.message(fb.SESSION, [(253, "uint32", t0 + 600), (2, "uint32", t0), (7, "uint32", 600_000)])
    assert refused(odd.build()) == "no_session"
    # a watch that lost its clock counts seconds from power-on: no real date, so no place
    lost = fb.Fit().message(fb.FILE_ID, [(0, "enum", 4), (1, "uint16", fb.GARMIN)])
    lost.message(fb.SESSION, [(253, "uint32", 4000), (2, "uint32", 400), (7, "uint32", 600_000)])
    assert refused(lost.build()) == "no_session"
    # no duration, or one of three days
    for elapsed in (0, 3 * 24 * 3600 * 1000):
        times: list[fb.Field] = [
            (2, "uint32", fb.fit_time(START)), (7, "uint32", elapsed), (8, "uint32", elapsed),
        ]  # fmt: skip
        f = fb.Fit().message(fb.SESSION, times)
        assert refused(f.build()) == "no_session"


def test_numbers_out_of_range_are_dropped_not_kept() -> None:
    t0 = fb.fit_time(START)
    f = fb.Fit().message(fb.FILE_ID, [(0, "enum", 4), (1, "uint16", fb.GARMIN), (2, "uint16", 1)])
    f.message(fb.SESSION, [
        (253, "uint32", t0 + 600), (2, "uint32", t0), (5, "enum", 10), (6, "enum", 20),
        (7, "uint32", 600_000), (8, "uint32", 590_000), (11, "uint16", 60_000),
        (16, "uint8", 12), (17, "uint8", 254), (24, "uint8", 99), (137, "uint8", 0),
        (168, "sint32", -5 * 65536), (59, "uint32", 900_000),
        (65, "uint32", [5_000, 10_000_000_00, 0, 0, 0]),
    ])  # fmt: skip
    for start, seconds, kind, reps, kg16 in (
        (t0 + 60, 40_000, 1, 2000, 60_000),  # reps and a weight no person lifts
        (t0 + 86_400, 40_000, 1, 8, 800),  # a day after the activity
        (t0 + 120, 40_000, 7, 8, 800),  # neither active nor rest
        (t0 + 200, 20_000_000, 1, 8, 800),  # five and a half hours long
    ):
        f.message(fb.SET, [(254, "uint32", start + 40), (6, "uint32", start),
                           (0, "uint32", seconds), (5, "uint8", kind), (3, "uint16", reps),
                           (4, "uint16", kg16)], local=2)  # fmt: skip
    a = read_fit(f.build())
    assert (a.duration_s, a.elapsed_s, a.moving_s) == (590, 600, None)
    assert (a.avg_hr, a.max_hr, a.kcal, a.aerobic_te, a.anaerobic_te, a.load) == (
        None, None, None, None, None, None,
    )  # fmt: skip
    assert a.zones == (5, 0, 0, 0, 0)  # the impossible zone time counts as nothing
    assert a.sets == (dev.SetSpan(60, 40, "active", None, None),)


def test_fields_of_the_wrong_type_never_reach_the_numbers() -> None:
    """A file may declare any field as any type: a duration as text, a heart rate as bytes."""
    t0 = fb.fit_time(START)
    f = fb.Fit().message(fb.FILE_ID, [(0, "string", "x"), (1, "string", "garmin"),
                                      (2, "byte", [1, 2, 3, 4])])  # fmt: skip
    f.message(fb.SESSION, [
        (253, "uint32", t0 + 600), (2, "uint32", t0), (7, "string", "600"),
        (8, "uint32", 600_000), (16, "byte", [118, 119, 120, 121]), (17, "string", "156"),
        (11, "string", "310"), (5, "string", "training"), (65, "string", "zones"),
        (24, "sint32", [1, 2]),
    ])  # fmt: skip
    f.message(fb.TIME_IN_ZONE, [(0, "uint16", 18), (2, "string", "none")])
    f.message(fb.SET, [(254, "uint32", t0 + 90), (0, "string", "long"), (5, "string", "active")])
    a = read_fit(f.build())
    assert (a.started_at, a.duration_s, a.elapsed_s) == (START, 600, 600)
    assert (a.avg_hr, a.max_hr, a.kcal, a.zones, a.aerobic_te, a.device) == (
        None, None, None, None, None, None,
    )  # fmt: skip
    assert a.sets == () and a.sport == "other"
    # a date written as text, as a float or as a number far too big is no date: no span
    for kind, value in (("string", "now"), ("sint32", -5), ("uint32", 1000)):
        f.message(fb.SET, [(254, kind, value), (0, "uint32", 40_000), (5, "uint8", 1)])
    assert read_fit(f.build()).sets == ()


def test_only_the_first_file_of_a_chain_is_read() -> None:
    first, second = fb.strength(START), fb.run(datetime(2026, 12, 1, 6, 0))
    assert read_fit(first + second) == read_fit(first)
    assert read_fit(first + b"anything at all behind the end mark") == read_fit(first)


def test_parse_limits_stop_a_huge_file() -> None:
    assert (devices.MAX_MESSAGES, devices.MAX_CPU_S, devices.MAX_BYTES) == (
        100_000, 5.0, 8 * 1024 * 1024,
    )  # fmt: skip
    # 120,000 two-byte messages of a kind nobody knows, in 240 KB
    tiny = struct.pack("<BBBHB", 0x40, 0, 0, 0xFF00, 1) + struct.pack("<BBB", 0, 1, 0x02)
    assert refused(fb.wrap(tiny + b"\x00\x07" * 120_000)) == "limits"
    # a message built to be slow to decode (255 fields that each look up 24 others): the CPU
    # limit is checked on every message, so a small budget stops it at once
    slow = struct.pack("<BBBHB", 0x40, 0, 0, 21, 255) + struct.pack("<BBB", 3, 1, 0x02) * 255
    slow += (b"\x00" + b"\x01" * 255) * 400
    with pytest.raises(FitRefused) as caught:
        read_fit(fb.wrap(slow), max_cpu_s=0.2)
    assert caught.value.reason == "limits"
    with pytest.raises(FitRefused) as caught:
        read_fit(fb.strength(START), max_messages=50)
    assert caught.value.reason == "limits"
    # a real hour with a record every second is far inside both limits
    hour = fb.strength(START, duration_s=3600, record_every_s=1, positions=(LAT, LONG))
    assert read_fit(hour).duration_s == 3600


# --- zips -----------------------------------------------------------------------------------


def _patch(data: bytes, mark: bytes, offset: int, fmt: str, value: int) -> bytes:
    """Overwrite one number of every zip record that starts with ``mark``."""
    out = bytearray(data)
    at = out.find(mark)
    while at >= 0:
        struct.pack_into(fmt, out, at + offset, value)
        at = out.find(mark, at + 4)
    return bytes(out)


def test_a_zip_with_the_file_is_read() -> None:
    fit = fb.strength(START)
    for compress in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
        z = fb.zipped(("21234567890_ACTIVITY.fit", fit), compress=compress)
        assert unzip(z) == fit
        assert read_upload(z) == read_upload(fit)  # the same activity, the same hash
    assert unzip(fb.zipped(("A.FIT", fit))) == fit  # the name's case does not matter


def test_zip_bomb_and_extra_entries_are_refused() -> None:
    fit = fb.strength(START)
    # more than the activity file
    assert refused(fb.zipped(("a.fit", fit), ("readme.txt", b"hello"))) == "zip_entries"
    assert refused(fb.zipped(("notes.txt", b"hello"))) == "zip_entries"
    assert refused(fb.zipped(("folder/", b""), ("folder/a.fit", fit))) == "zip_entries"
    assert refused(fb.zipped(*[(f"{n}.fit", fit) for n in range(4)])) == "zip_entries"
    assert refused(fb.zipped()) == "zip_entries"  # an empty zip (it starts with its end mark)
    # thousands of entries: refused from the zip's last record, before its table is read
    many = fb.zipped(*[(f"{n}.fit", b"") for n in range(3000)])
    assert refused(many) == "zip_entries"
    # the same zip claiming to hold one entry: its table is still too long for three
    assert refused(_patch(_patch(many, b"PK\x05\x06", 8, "<H", 1), b"PK\x05\x06", 10, "<H", 1)) == (
        "zip_entries"
    )
    # a bomb: 9 MB of zeros in 9 KB; its own table says it is too big
    bomb = fb.zipped(("a.fit", b"\x00" * (devices.MAX_BYTES + 1024 * 1024)))
    assert len(bomb) < 20_000 and refused(bomb) == "too_big"
    # the same bomb lying about its size (in the table and in front of the data): unpacking
    # stops at what the table says, and the check sum does not fit
    liar = _patch(_patch(bomb, b"PK\x01\x02", 24, "<I", 1000), b"PK\x03\x04", 22, "<I", 1000)
    assert refused(liar) == "bad_zip"
    # encrypted, a packing other than stored or deflated, not a zip at all, a zip cut short
    good = fb.zipped(("a.fit", fit))
    assert refused(_patch(good, b"PK\x01\x02", 8, "<H", 1)) == "bad_zip"
    assert refused(_patch(good, b"PK\x01\x02", 10, "<H", 12)) == "bad_zip"  # bzip2
    assert refused(b"PK\x03\x04" + b"\x00" * 100) == "bad_zip"
    assert refused(good[: len(good) // 2]) == "bad_zip"
    assert refused(good[:-10]) == "bad_zip"
    # a zip in a zip is a zip entry that is not a FIT file
    assert refused(fb.zipped(("a.fit", good))) == "not_fit"
