"""Fill a THROWAWAY database with four weeks of synthetic mornings, for screenshots and demos.

    HUB_DATABASE_URL=sqlite:////tmp/x/hub.db python scripts/seed_demo.py [--user NAME] [YYYY-MM-DD]

Run it after ``homehub migrate`` and ``homehub create-user``. The rows go into the private space
of ``--user`` (default: the owner); run it once per person for a family demo. The date (default:
today in Vilnius) is "today" and stays empty: the days before it get a one thing, sometimes an
extra or two, an evening answer and now and then a win. The day before it is left open (its
evening was skipped), so the morning offers its one thing again. Never point this at a real
database.
"""

import argparse
import os
import random
import sys
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from homehub.core import spaces
from homehub.core.models import User
from homehub.core.scope import scoped_session, space_id_of
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from homehub_morning.models import Day, Item, Mit, MorningSettings

ONE_THINGS = [
    "Write the quarterly report",
    "Review Robin's pull request",
    "Plan the garden layout",
    "Draft the conference talk",
    "Finish the tax form",
    "Outline the workshop",
    "Fix the bike brakes",
    "Sort the photo library",
]
EXTRAS = [
    "Pay the electricity bill",
    "Book the dentist",
    "Sort the receipts",
    "Call grandma",
    "Lunch with Kim",
    "Water the plants",
]
WHENS = ["Morning", "After lunch", "Evening", "9:00 at my desk", None, None]
WINS = [
    "Finished early and went for a walk",
    "Good talk with Kim",
    "Report out the door",
    None,
    None,
]


def main() -> None:
    url = os.environ.get("HUB_DATABASE_URL", "")
    if not url.startswith("sqlite:////tmp/"):
        sys.exit("refusing: HUB_DATABASE_URL must be a throwaway sqlite file under /tmp")
    parser = argparse.ArgumentParser(description="Seed four weeks of demo data for one person.")
    parser.add_argument("--user", help="username (default: the owner)")
    parser.add_argument("today", nargs="?", type=date.fromisoformat)
    args = parser.parse_args()
    today = args.today or datetime.now(ZoneInfo("Europe/Vilnius")).date()
    rng = random.Random(7)  # noqa: S311 (demo data, not security)
    factory = sessionmaker(create_engine(url))
    with factory() as lookup:
        where = User.username == args.user if args.user else User.role == "owner"
        user = lookup.scalar(select(User).where(where))
        if user is None:
            sys.exit("refusing: no such user (make one with `homehub create-user`)")
        user_id, space_id = user.id, spaces.ensure_personal_space(lookup, user).id
    with scoped_session(factory, space_id, user_id=user_id) as db:
        if db.scalar(select(Item.id).limit(1)) is not None:
            sys.exit("refusing: this person already has morning data")
        if db.get(MorningSettings, space_id_of(db)) is None:
            db.add(MorningSettings(nudge_morning="08:30", nudge_evening="21:00"))
        skipped = {today - timedelta(days=n) for n in (6, 13, 14, 22)}
        for n in range(27, 0, -1):
            day = today - timedelta(days=n)
            if day in skipped:
                continue
            closed = n > 1  # yesterday's evening was skipped
            stamp = datetime.combine(day, time(6, 5))
            evening = stamp + timedelta(hours=13)
            titles = [rng.choice(ONE_THINGS), *rng.sample(EXTRAS, rng.choice([0, 0, 1, 2]))]
            did_it = rng.choice(["yes", "yes", "yes", "partly", "no", None]) if closed else None
            db.add(
                Day(
                    date=day,
                    committed_at=stamp,
                    evening_done_at=evening if closed else None,
                    if_then_when=rng.choice(WHENS),
                    did_it=did_it,
                    good_thing=rng.choice(WINS) if closed else None,
                )
            )
            for rank, title in enumerate(titles, 1):
                if rank == 1:
                    done = did_it == "yes" or (did_it is None and closed and rng.random() < 0.6)
                else:
                    done = rng.random() < 0.7
                # What a closed day left open is long since picked again or dropped; only
                # yesterday's is still waiting.
                open_state = "dropped" if closed else "planned"
                item = Item(
                    title=title,
                    state="done" if done else open_state,
                    source="quick",
                    created_at=stamp,
                    updated_at=stamp,
                    done_at=stamp + timedelta(hours=6) if done else None,
                )
                db.add(item)
                db.flush()
                db.add(
                    Mit(
                        date=day,
                        item_id=item.id,
                        rank=rank,
                        outcome="done" if done else ("missed" if closed else None),
                        done_at=stamp + timedelta(hours=6) if done else None,
                        created_at=stamp,
                    )
                )
        for title, state in [
            ("Renew the passport", "later"),
            ("Learn to bake sourdough", "later"),
            ("Return the library books", "inbox"),
            ("Ask Sam about the trip", "inbox"),
            ("Order printer ink", "inbox"),
        ]:
            stamp = datetime.combine(today - timedelta(days=2), time(7))
            db.add(
                Item(title=title, state=state, source="quick", created_at=stamp, updated_at=stamp)
            )
        db.commit()
    print(f"seeded four weeks before {today} for user {user_id}")


if __name__ == "__main__":
    main()
