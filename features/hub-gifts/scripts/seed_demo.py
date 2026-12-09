"""Fill a THROWAWAY Hub with one synthetic gift calendar and a birthday list, for screenshots and demos.

    HUB_DATABASE_URL=sqlite:////tmp/gifts-demo/hub.db uv run python scripts/seed_demo.py

It creates the database, a user ``alex`` (password ``demo-password``) and "Advent for Sam": 22
planned days in every status, a few shops and online orders, some ideas and a budget. Alex also gets
nine birthdays (one that passed two days ago, one today, some soon, a 29 February, one with no gift
planned) and both Gifts widgets on Home. A second user, ``casey`` (same password), has nobody on the
list: their Home shows the empty birthdays widget. It is made
to be looked at on 2026-12-03 (``GIFTS_FAKE_TODAY=2026-12-03T18:00`` with ``HUB_ENV=dev``).
Everything goes through the real API, on that same date: seeded on the real clock, every day
that has begun by now would be stored as given.

Never point this at a real database: it refuses anything outside ``/tmp``.
"""

import os
import sys
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from homehub import migrate
from homehub.app import create_app
from homehub.core.config import Settings
from homehub.core.db import make_engine, make_session_factory
from homehub.core.models import User
from homehub.core.security import hash_password
from PIL import Image, ImageDraw
from pydantic import SecretStr

from homehub_gifts import MIGRATIONS

API = "/api/gifts"
USERNAME = "alex"
EMPTY_USERNAME = "casey"
PASSWORD = "demo-password"  # noqa: S105 (a throwaway demo login, printed in the docs)
DEMO_NOW = "2026-12-03T18:00"

# day: (gift, notes, shop, link, price_cents, status). Days 21 and 23 stay empty.
Gift = tuple[str, str | None, str | None, str | None, int, str]
GIFTS: dict[int, Gift] = {
    1: ("Wool socks", "In the left winter boot", "Wool & Co", None, 1290, "given"),
    2: ("Marzipan", "Top shelf, behind the tea", "Market hall", None, 650, "given"),
    3: (
        "Scarf",
        "Under the pillow\nThe grey one, not the blue.",
        "Wool & Co",
        None,
        2400,
        "wrapped",
    ),
    4: ("Tea sampler", "In the kettle cupboard", "Tea house", None, 980, "arrived"),
    5: ("Hand cream", "Coat pocket", "Pharmacy", None, 750, "to_buy"),
    6: ("Paperback novel", "On the reading chair", "Corner bookshop", None, 1300, "to_buy"),
    7: (
        "Cinema tickets",
        "Inside the cereal box",
        "Old cinema",
        "https://tickets.example/dec",
        1800,
        "ordered",
    ),
    8: (
        "Enamel mug",
        "Next to the coffee",
        "Mug studio",
        "https://mugs.example/blue",
        1600,
        "to_buy",
    ),
    9: ("Beeswax candle", "On the windowsill", "Market hall", None, 800, "to_buy"),
    10: (
        "Framed photo print",
        "On the desk, face down",
        "Print lab",
        "https://prints.example/frame",
        2200,
        "to_buy",
    ),
    11: ("Chocolate bar", None, "Market hall", None, 450, "idea"),
    12: ("Notebook", "In the work bag", "Corner bookshop", None, 1100, "to_buy"),
    13: ("Gloves", None, "Wool & Co", None, 1900, "idea"),
    14: (
        "Puzzle, 500 pieces",
        "Under the sofa cushion",
        "Toy post",
        "https://toys.example/puzzle",
        1500,
        "ordered",
    ),
    15: ("Bath salts", None, "Pharmacy", None, 600, "idea"),
    16: (
        "Concert ticket",
        "Inside a book",
        "City hall box office",
        "https://tickets.example/concert",
        3500,
        "to_buy",
    ),
    17: ("Honey jar", None, "Market hall", None, 700, "idea"),
    18: ("Bookmark", None, "Corner bookshop", None, 350, "idea"),
    19: ("Slippers", None, "Mug studio", "https://mugs.example/slippers", 2800, "idea"),
    20: ("Board game", None, "Toy post", "https://toys.example/game", 3200, "idea"),
    22: ("Cookie cutters", None, "Market hall", None, 900, "idea"),
    24: (
        "Desk lamp",
        "Under the tree, last",
        "Lamp house",
        "https://lamps.example/classic",
        8900,
        "ordered",
    ),
}
# (text, price_cents, day it is used for)
IDEAS: list[tuple[str, int | None, int | None]] = [
    ("Beeswax candle", 800, 9),
    ("They mentioned a new umbrella", None, None),
    ("Liked the ceramic bowl at the market", 1400, None),
    ("Wants to try a pottery class", 3000, None),
]

# Birthdays, seen on 3 December 2026. "years": gift and bought per birthday year.
PEOPLE: list[dict[str, Any]] = [
    {
        "name": "Robin",
        "group": "friends",
        "birth_day": 1,
        "birth_month": 12,
        "years": {2026: {"gift": "Vinyl record"}},
    },
    {
        "name": "Mila",
        "group": "family",
        "birth_day": 3,
        "birth_month": 12,
        "birth_year": 2017,
        "starred": True,
        "ideas": "Loves building sets and anything with horses.",
        "years": {2025: {"gift": "A kite", "bought": True}, 2026: {"gift": "Brick set"}},
    },
    {"name": "Aunt Vera", "group": "family", "birth_day": 10, "birth_month": 12},
    {
        "name": "Noah",
        "group": "friends",
        "birth_day": 15,
        "birth_month": 12,
        "birth_year": 1996,
        "years": {2026: {"gift": "Board game", "bought": True}},
    },
    {"name": "Kim", "group": "other", "birth_day": 10, "birth_month": 1, "gift_on": False},
    {
        "name": "Uncle Ben",
        "group": "family",
        "birth_day": 22,
        "birth_month": 1,
        "birth_year": 1967,
        "years": {2027: {"gift": "Fishing reel"}},
    },
    {
        "name": "Grandpa Ted",
        "group": "family",
        "birth_day": 29,
        "birth_month": 2,
        "birth_year": 1948,
        "starred": True,
    },
    {
        "name": "Mum",
        "group": "family",
        "birth_day": 14,
        "birth_month": 4,
        "birth_year": 1962,
        "starred": True,
        "ideas": "A weekend at the lake. New garden gloves.",
    },
    {"name": "Leo", "group": "friends", "birth_day": 20, "birth_month": 6},
]
# Both Gifts widgets on Home (core: PUT /api/home/layout).
HOME = {"widgets": [{"id": "gifts:gifts-birthdays"}, {"id": "gifts:gifts-today"}]}


def scarf_photo() -> bytes:
    """A drawn picture (no camera, no EXIF): a folded grey scarf."""
    image = Image.new("RGB", (900, 600), (238, 232, 222))
    pixels = ImageDraw.Draw(image)
    for row in range(6):
        shade = 120 + row * 12
        pixels.rounded_rectangle(
            [180, 140 + row * 52, 720, 196 + row * 52], radius=22, fill=(shade, shade, shade + 6)
        )
    for x in range(200, 720, 26):
        pixels.line([(x, 452), (x, 500)], fill=(110, 110, 118), width=5)
    out = BytesIO()
    image.save(out, "JPEG", quality=88)
    return out.getvalue()


def main() -> None:
    url = os.environ.get("HUB_DATABASE_URL", "")
    if not url.startswith("sqlite:////tmp/"):
        sys.exit("refusing: HUB_DATABASE_URL must be a throwaway sqlite file under /tmp")
    if os.environ.get("HUB_ENV", "").strip().lower() in ("prod", "production"):
        sys.exit("refusing: HUB_ENV is prod")
    database = Path(url.removeprefix("sqlite:///"))
    database.parent.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("GIFTS_DATA_DIR", str(database.parent / "gifts"))
    # The demo's own evening, unless the caller picked another one (a fake date needs HUB_ENV).
    os.environ.setdefault("HUB_ENV", "dev")
    os.environ.setdefault("GIFTS_FAKE_TODAY", DEMO_NOW)

    settings = Settings(_env_file=None, database_url=SecretStr(url), cookie_secure=False)  # type: ignore[call-arg]
    engine = make_engine(settings)
    migrate.upgrade(engine, {"gifts": MIGRATIONS})
    with make_session_factory(engine)() as db:
        db.add(User(username=USERNAME, password_hash=hash_password(PASSWORD)))
        db.add(User(username=EMPTY_USERNAME, password_hash=hash_password(PASSWORD)))
        db.commit()
    engine.dispose()

    def ok(response: Any) -> Any:
        if response.status_code >= 400:
            sys.exit(f"seed failed: {response.status_code} {response.text}")
        return response.json() if response.content else None

    with TestClient(create_app(settings)) as owner:
        ok(owner.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD}))
        calendar = ok(
            owner.post(
                f"{API}/calendars",
                json={
                    "title": "Advent for Sam",
                    "recipient_name": "Sam",
                    "start_date": "2026-12-01",
                    "budget_cents": 40000,
                },
            )
        )
        cid = calendar["id"]
        for text, price, day in IDEAS:
            idea = ok(
                owner.post(
                    f"{API}/calendars/{cid}/ideas", json={"text": text, "price_cents": price}
                )
            )
            if day is not None:
                ok(owner.post(f"{API}/calendars/{cid}/ideas/{idea['id']}/use", json={"day": day}))
        for day, (gift, notes, shop, link, price, status) in GIFTS.items():
            body = {
                "gift_name": gift,
                "notes": notes,
                "shop": shop,
                "link_url": link,
                "price_cents": price,
                "status": status,
            }
            ok(owner.patch(f"{API}/calendars/{cid}/doors/{day}", json=body))
        ok(owner.post(f"{API}/calendars/{cid}/photos", params={"day": 3}, content=scarf_photo()))
        for person in PEOPLE:
            years = person.get("years", {})
            body = {key: value for key, value in person.items() if key != "years"}
            saved = ok(owner.post(f"{API}/people", json=body))
            for year, row in years.items():
                ok(owner.patch(f"{API}/people/{saved['id']}/years/{year}", json=row))
        ok(owner.put("/api/home/layout", json=HOME))
    # The second user has nobody on the list: their Home shows the empty birthdays widget.
    with TestClient(create_app(settings)) as nobody:
        ok(nobody.post("/api/auth/login", json={"username": EMPTY_USERNAME, "password": PASSWORD}))
        ok(nobody.put("/api/home/layout", json=HOME))
    print(
        f"seeded: calendar {cid}, {len(PEOPLE)} birthdays, "
        f"logins {USERNAME} and {EMPTY_USERNAME} / {PASSWORD}"
    )


if __name__ == "__main__":
    main()
