"""Small valid FIT files written from made-up numbers.

**No real activity file ever enters the repo**: every test file is built here, byte by byte, as
the FIT protocol says: a 14-byte header (size, protocol, profile, body length, ``.FIT``, the
header's CRC), then definition and data messages, then the CRC of everything before it.
:class:`Fit` writes any message from ``(field number, base type, value)`` triples;
:func:`strength` and :func:`run` build whole activities shaped like a watch's own (a file id,
the device, the sport, one ``record`` a few seconds apart, ``set`` messages, a lap, a session,
the time in heart-rate zones). Field numbers are the FIT profile's; names and numbers are
invented.
"""

import io
import struct
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

FIT_EPOCH = 631065600  # 1989-12-31 00:00 UTC as a Unix time

# base type -> (the type byte, the struct letter)
TYPES: dict[str, tuple[int, str]] = {
    "enum": (0x00, "B"),
    "sint8": (0x01, "b"),
    "uint8": (0x02, "B"),
    "sint16": (0x83, "h"),
    "uint16": (0x84, "H"),
    "sint32": (0x85, "i"),
    "uint32": (0x86, "I"),
    "uint32z": (0x8C, "I"),
    "byte": (0x0D, "B"),
}
STRING = 0x07

# global message numbers (the FIT profile)
FILE_ID, SPORT, SESSION, LAP, RECORD, EVENT, DEVICE_INFO = 0, 12, 18, 19, 20, 21, 23
ACTIVITY, TIME_IN_ZONE, SET = 34, 216, 225

GARMIN, FR265, FENIX7 = 1, 4257, 3906
TRAINING, RUNNING, STRENGTH, GENERIC = 10, 1, 20, 0

Field = tuple[int, str, Any]  # (field number, base type, value | list of values | str)

_CRC_TABLE = (
    0x0000, 0xCC01, 0xD801, 0x1400, 0xF001, 0x3C00, 0x2800, 0xE401,
    0xA001, 0x6C00, 0x7800, 0xB401, 0x5000, 0x9C01, 0x8801, 0x4400,
)  # fmt: skip


def crc16(data: bytes, crc: int = 0) -> int:
    """The FIT CRC (the protocol's own 16-entry table), written here on its own."""
    for byte in data:
        tmp = _CRC_TABLE[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _CRC_TABLE[byte & 0xF]
        tmp = _CRC_TABLE[crc & 0xF]
        crc = ((crc >> 4) & 0x0FFF) ^ tmp ^ _CRC_TABLE[(byte >> 4) & 0xF]
    return crc


def fit_time(at: datetime) -> int:
    """Seconds since the FIT epoch; a naive datetime is UTC."""
    aware = at if at.tzinfo is not None else at.replace(tzinfo=UTC)
    return int(aware.timestamp()) - FIT_EPOCH


def header(body_size: int, crc: bool = True) -> bytes:
    head = struct.pack("<BBHI4s", 14, 0x20, 2140, body_size, b".FIT")
    return head + struct.pack("<H", crc16(head) if crc else 0)


def wrap(body: bytes) -> bytes:
    """A header in front of ``body`` and the file CRC behind it."""
    data = header(len(body)) + body
    return data + struct.pack("<H", crc16(data))


class Fit:
    """A FIT body under construction. A message whose shape (number and fields) equals the
    last one of its local slot reuses that definition, as a watch does."""

    def __init__(self) -> None:
        self.body = bytearray()
        self.messages = 0
        self._shapes: dict[int, tuple[Any, ...]] = {}

    def message(self, number: int, fields: Sequence[Field], local: int = 0) -> "Fit":
        defs: list[tuple[int, int, int]] = []
        data = bytearray()
        for def_num, kind, value in fields:
            if kind == "string":
                raw = str(value).encode() + b"\x00"
                defs.append((def_num, len(raw), STRING))
                data += raw
                continue
            type_byte, letter = TYPES[kind]
            values = list(value) if isinstance(value, list | tuple) else [value]
            packed = struct.pack(f"<{len(values)}{letter}", *values)
            defs.append((def_num, len(packed), type_byte))
            data += packed
        shape = (number, tuple(defs))
        if self._shapes.get(local) != shape:
            self._shapes[local] = shape
            self.body += struct.pack("<BBBHB", 0x40 | local, 0, 0, number, len(defs))
            for d in defs:
                self.body += struct.pack("<BBB", *d)
        self.body += bytes([local]) + data
        self.messages += 1
        return self

    def raw(self, data: bytes) -> "Fit":
        self.body += data
        return self

    def build(self) -> bytes:
        return wrap(bytes(self.body))


@dataclass(frozen=True)
class Set:
    """One set on the watch: ``active_s`` of work, then ``rest_s`` of rest before the next."""

    active_s: int = 40
    rest_s: int = 120
    reps: int | None = 8
    weight_kg: float | None = None


SETS = (Set(42, 120, 8, 60.0), Set(40, 150, 8, 60.0), Set(45, 90, 7, 60.0), Set(38, 0, 10))
ZONES = (240, 300, 180, 60, 0)  # seconds in zones 1 to 5 (with 45 s under zone 1: 825 s)


def strength(
    start: datetime,
    *,
    sets: Sequence[Set] = SETS,
    warmup_s: int = 300,
    zones: Sequence[int] | None = ZONES,
    below_zone_1_s: int = 45,
    avg_hr: int | None = 118,
    max_hr: int | None = 156,
    kcal: int | None = 310,
    aerobic_te: float | None = 2.4,
    anaerobic_te: float | None = 1.1,
    load: float | None = 62.0,
    manufacturer: int = GARMIN,
    product: int = FR265,
    product_name: str | None = None,
    sport: tuple[int, int] = (TRAINING, STRENGTH),
    sport_name: str | None = "Strength",
    positions: tuple[int, int] | None = None,
    record_every_s: int = 5,
    set_start_times: bool = True,
    serial: int = 3_300_000_001,
    duration_s: int | None = None,
) -> bytes:
    """A strength activity as a watch writes it. ``positions``: a (lat, long) pair in
    semicircles put into every record, the lap and the session (a watch does that outdoors);
    ``product_name``: free text in the file id and the device message."""
    t0 = fit_time(start)
    work = sum(s.active_s + s.rest_s for s in sets)
    total = duration_s if duration_s is not None else warmup_s + work
    end = t0 + total
    f = Fit()
    file_id: list[Field] = [
        (0, "enum", 4), (1, "uint16", manufacturer), (2, "uint16", product),
        (3, "uint32z", serial), (4, "uint32", t0),
    ]  # fmt: skip
    device: list[Field] = [
        (253, "uint32", t0), (0, "uint8", 0), (2, "uint16", manufacturer),
        (4, "uint16", product), (3, "uint32z", serial), (5, "uint16", 1912),
    ]  # fmt: skip
    if product_name is not None:
        file_id.append((8, "string", product_name))
        device.append((27, "string", product_name))
    f.message(FILE_ID, file_id)
    f.message(DEVICE_INFO, device)
    strap: list[Field] = [
        (253, "uint32", t0), (0, "uint8", 1), (2, "uint16", GARMIN), (4, "uint16", 3995),
        (3, "uint32z", 77), (5, "uint16", 100),
    ]  # fmt: skip
    f.message(DEVICE_INFO, strap)  # a sensor: never the device's name
    kind: list[Field] = [(0, "enum", sport[0]), (1, "enum", sport[1])]
    if sport_name is not None:
        kind.append((3, "string", sport_name))
    f.message(SPORT, kind)
    f.message(EVENT, [(253, "uint32", t0), (0, "enum", 0), (1, "enum", 0)])
    for i, second in enumerate(range(0, total, max(1, record_every_s))):
        rec: list[Field] = [(253, "uint32", t0 + second), (3, "uint8", 95 + (i * 7) % 60)]
        if positions is not None:
            rec += [(0, "sint32", positions[0] + i), (1, "sint32", positions[1] - i),
                    (2, "uint16", 2600 + i % 5)]  # fmt: skip
        f.message(RECORD, rec, local=1)
    at = t0 + warmup_s
    index = 0
    for s in sets:
        spans = [(1, s.active_s, s.reps, s.weight_kg)]
        if s.rest_s:
            spans.append((0, s.rest_s, None, None))
        for set_type, seconds, reps, kg in spans:
            row: list[Field] = [
                (254, "uint32", at + seconds), (0, "uint32", seconds * 1000),
                (3, "uint16", 0xFFFF if reps is None else reps),
                (4, "uint16", 0xFFFF if kg is None else round(kg * 16)),
                (5, "uint8", set_type), (10, "uint16", index),
            ]  # fmt: skip
            if set_start_times:
                row.append((6, "uint32", at))
            f.message(SET, row, local=2)
            at += seconds
            index += 1
    place: list[Field] = []
    if positions is not None:
        lat, long = positions
        place = [
            (3, "sint32", lat), (4, "sint32", long), (29, "sint32", lat + 900),
            (30, "sint32", long + 900), (31, "sint32", lat - 900), (32, "sint32", long - 900),
        ]  # fmt: skip
    f.message(LAP, [(253, "uint32", end), (2, "uint32", t0), (7, "uint32", total * 1000),
                    *place[:2]])  # fmt: skip
    session: list[Field] = [
        (253, "uint32", end), (2, "uint32", t0), (5, "enum", sport[0]), (6, "enum", sport[1]),
        (7, "uint32", total * 1000), (8, "uint32", total * 1000),
        (11, "uint16", 0xFFFF if kcal is None else kcal),
        (16, "uint8", 0xFF if avg_hr is None else avg_hr),
        (17, "uint8", 0xFF if max_hr is None else max_hr),
        (24, "uint8", 0xFF if aerobic_te is None else round(aerobic_te * 10)),
        (137, "uint8", 0xFF if anaerobic_te is None else round(anaerobic_te * 10)),
        (168, "sint32", 0x7FFFFFFF if load is None else round(load * 65536)),
        *place,
    ]  # fmt: skip
    f.message(SESSION, session)
    if zones is not None:
        # as a watch writes it: the time under zone 1, zones 1 to 5, the time above the top
        times = [below_zone_1_s * 1000, *(z * 1000 for z in zones), 0]
        f.message(TIME_IN_ZONE, [(253, "uint32", end), (0, "uint16", SESSION), (1, "uint16", 0),
                                 (2, "uint32", times),
                                 (6, "uint8", [96, 115, 134, 153, 172, 191])])  # fmt: skip
    f.message(ACTIVITY, [(253, "uint32", end), (0, "uint32", total * 1000), (1, "uint16", 1),
                         (2, "enum", 0)])  # fmt: skip
    return f.build()


def run(start: datetime, *, minutes: int = 30, **kw: Any) -> bytes:
    """A run outdoors: no sets, positions in every record."""
    kw.setdefault("positions", (652_000_000, 301_000_000))
    kw.setdefault("sport_name", "Run")
    return strength(
        start, sets=(), warmup_s=0, duration_s=minutes * 60, sport=(RUNNING, GENERIC), **kw
    )


def zipped(*files: tuple[str, bytes], compress: int = zipfile.ZIP_DEFLATED) -> bytes:
    """Garmin's "Export Original": a zip with the activity file in it."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compress) as z:
        for name, data in files:
            z.writestr(name, data)
    return out.getvalue()
