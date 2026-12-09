"""Photos: EXIF goes, big pictures shrink, files stay private and leave with their calendar."""

from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from homehub_gifts import photos
from tests.conftest import API, make_calendar, picture, upload


def stored(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "gifts-data").rglob("*.webp"))


def test_upload_strips_exif_and_gps_and_stores_webp(alex: TestClient, tmp_path: Path) -> None:
    cid = make_calendar(alex)["id"]
    original = picture(gps=True)
    with Image.open(BytesIO(original)) as source:
        assert source.getexif().get_ifd(0x8825), "the fixture must carry GPS data"
    assert b"SyntheticCam" in original

    response = upload(alex, cid, original)
    assert response.status_code == 201
    meta = response.json()
    # Orientation 6 means the picture is rotated: it is turned upright before EXIF is dropped.
    assert (meta["width"], meta["height"], meta["mime"]) == (480, 640, "image/webp")

    [path] = stored(tmp_path)
    assert path == tmp_path / "gifts-data" / "photos" / "1" / f"{meta['id']}.webp"
    data = path.read_bytes()
    assert meta["bytes"] == len(data)
    assert b"SyntheticCam" not in data and b"Exif" not in data and b"EXIF" not in data
    with Image.open(BytesIO(data)) as saved:
        assert saved.format == "WEBP"
        assert not saved.getexif()
        assert not saved.getexif().get_ifd(0x8825)
        assert (
            "exif" not in saved.info and "icc_profile" not in saved.info and "xmp" not in saved.info
        )
    assert path.stat().st_mode & 0o077 == 0  # private to the Hub's user

    served = alex.get(f"{API}/calendars/{cid}/photos/{meta['id']}")
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"
    assert served.content == data


def test_large_pictures_are_resized_to_1600(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    meta = upload(alex, cid, picture(size=(4000, 3000))).json()
    assert (meta["width"], meta["height"]) == (1600, 1200)
    tall = upload(alex, cid, picture(size=(900, 3600))).json()
    assert (tall["width"], tall["height"]) == (400, 1600)
    small = upload(alex, cid, picture(size=(300, 200))).json()
    assert (small["width"], small["height"]) == (300, 200)  # never enlarged


def test_png_with_transparency_and_webp_are_accepted(alex: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    out = BytesIO()
    Image.new("RGBA", (50, 50), (0, 255, 0, 128)).save(out, "PNG")
    assert upload(alex, cid, out.getvalue()).status_code == 201
    assert upload(alex, cid, picture("WEBP")).status_code == 201


@pytest.mark.parametrize(
    "data",
    [
        b"not a picture at all",
        b"GIF89a" + b"\x00" * 64,
        b"\xff\xd8\xff\xe0" + b"\x00" * 64,  # a JPEG header and nothing else
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
        picture()[:200],
    ],
)
def test_other_files_are_refused(alex: TestClient, tmp_path: Path, data: bytes) -> None:
    cid = make_calendar(alex)["id"]
    assert upload(alex, cid, data).status_code == 422
    assert stored(tmp_path) == []


def test_empty_and_oversized_uploads_are_refused(
    alex: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cid = make_calendar(alex)["id"]
    assert upload(alex, cid, b"").status_code == 422
    assert upload(alex, cid, b"\x00" * (8 * 1024 * 1024 + 1)).status_code == 413
    # The limit also holds when the declared length lies (a chunked body).
    monkeypatch.setattr("homehub_gifts.config.MAX_UPLOAD_BYTES", 1000)

    def chunks() -> list[bytes]:
        return [b"\x00" * 600, b"\x00" * 600]

    response = alex.post(f"{API}/calendars/{cid}/photos", content=iter(chunks()))
    assert response.status_code == 413
    assert stored(tmp_path) == []


def test_a_decompression_bomb_is_refused(alex: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    cid = make_calendar(alex)["id"]
    monkeypatch.setattr(photos, "MAX_PIXELS", 10_000)
    assert upload(alex, cid, picture(size=(200, 200))).status_code == 422


def test_upload_to_a_door_replaces_and_deletes_the_old_photo(
    alex: TestClient, tmp_path: Path
) -> None:
    cid = make_calendar(alex)["id"]
    first = upload(alex, cid, picture(), day=3).json()["id"]
    assert alex.get(f"{API}/calendars/{cid}/doors/3").json()["photo_id"] == first
    second = upload(alex, cid, picture(size=(100, 100)), day=3).json()["id"]
    assert alex.get(f"{API}/calendars/{cid}/doors/3").json()["photo_id"] == second
    assert [path.name for path in stored(tmp_path)] == [f"{second}.webp"]
    assert alex.get(f"{API}/calendars/{cid}/photos/{first}").status_code == 404
    assert upload(alex, cid, picture(), day=25).status_code == 404
    assert upload(alex, cid, picture(), day=0).status_code == 422


def test_delete_photo_clears_the_door_and_the_file(alex: TestClient, tmp_path: Path) -> None:
    cid = make_calendar(alex)["id"]
    photo_id = upload(alex, cid, picture(), day=2).json()["id"]
    assert alex.delete(f"{API}/calendars/{cid}/photos/{photo_id}").status_code == 204
    assert alex.get(f"{API}/calendars/{cid}/doors/2").json()["photo_id"] is None
    assert stored(tmp_path) == []
    assert alex.delete(f"{API}/calendars/{cid}/photos/{photo_id}").status_code == 404


def test_deleting_a_calendar_removes_its_photos_from_disk(alex: TestClient, tmp_path: Path) -> None:
    keep = make_calendar(alex, title="Keep")["id"]
    kept = upload(alex, keep, picture(), day=1).json()["id"]
    gone = make_calendar(alex, title="Gone")["id"]
    upload(alex, gone, picture(), day=1)
    upload(alex, gone, picture())
    assert len(stored(tmp_path)) == 3
    assert alex.delete(f"{API}/calendars/{gone}").status_code == 204
    assert [path.name for path in stored(tmp_path)] == [f"{kept}.webp"]


def test_photo_limit_per_calendar(alex: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIFTS_MAX_PHOTOS_PER_CALENDAR", "2")
    cid = make_calendar(alex)["id"]
    assert upload(alex, cid, picture(), day=1).status_code == 201
    assert upload(alex, cid, picture(), day=2).status_code == 201
    assert upload(alex, cid, picture(), day=3).status_code == 409
    assert upload(alex, cid, picture(), day=1).status_code == 201  # replacing is not one more


def test_a_photo_is_served_only_to_its_owner(alex: TestClient, anon: TestClient) -> None:
    cid = make_calendar(alex)["id"]
    photo_id = upload(alex, cid, picture(), day=1).json()["id"]
    served = alex.get(f"{API}/calendars/{cid}/photos/{photo_id}")
    assert served.status_code == 200
    assert served.headers["cache-control"] == "private, no-store"
    assert served.headers["x-content-type-options"] == "nosniff"
    # No session: no photo. There is no static folder to guess at, and no link route any more.
    assert anon.get(f"{API}/calendars/{cid}/photos/{photo_id}").status_code == 401
    for guess in (
        f"/photos/1/{photo_id}.webp",
        f"/gifts/photos/1/{photo_id}.webp",
        f"{API}/photos/{photo_id}",
        f"{API}/open/{'x' * 43}/photos/{photo_id}",
    ):
        assert anon.get(guess).status_code == 404
