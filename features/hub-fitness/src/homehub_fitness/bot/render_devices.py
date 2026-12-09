"""A watch activity as the bot shows it. Pure: no database.

The reply to a sent file, in the private chat only (it holds heart-rate numbers):

```
Garmin Forerunner 265 · Strength · Mon 30 Nov
Time 52:00 · heart rate 118 on average, 156 at most
Zones 1–5: 4:00 · 15:00 · 20:00 · 8:00 · 2:00  ▂▆█▃▁
Sets on the watch: 14 · rest 2:12 on average (planned 2:00)
Training effect: 2.4 aerobic, 1.1 anaerobic
About 310 kcal (rough)
Next to: Mon 30 Nov · Upper A
```

The device's name stays in it (Garmin's attribution rule, kept even where it is not required).
Calories are always "about … (rough)": a wrist estimate. Reps and weights of the watch are not
shown: the logged sets are the truth.
"""

from collections.abc import Sequence
from datetime import date
from typing import Any

from homehub_fitness.bot import texts
from homehub_fitness.engine import device as dev
from homehub_fitness.services.common import WEEKDAY_SHORT

Keyboard = dict[str, Any]


def day_text(iso_day: str) -> str:
    """``Mon 30 Nov`` from an ISO date."""
    d = date.fromisoformat(iso_day)
    return f"{WEEKDAY_SHORT[d.weekday()]} {texts.short_date(d)}"


def session_text(day: str, name: str) -> str:
    return f"{day_text(day)} · {texts.esc(name)}"


def kcal_text(kcal: int) -> str:
    return f"About {kcal} kcal (rough)"


def lines(a: dict[str, Any]) -> list[str]:
    """The numbers of one activity (``services/devices.out``), a line each."""
    head = f"<b>{texts.esc(a['device'] or 'Watch')}</b> · {a['sport_label']} · "
    out = [head + day_text(a["date"])]
    time = f"Time {dev.clock(a['duration_s'])}"
    if a["avg_hr"] and a["max_hr"]:
        time += f" · heart rate {a['avg_hr']} on average, {a['max_hr']} at most"
    elif a["avg_hr"] or a["max_hr"]:
        word = "on average" if a["avg_hr"] else "at most"
        time += f" · heart rate {a['avg_hr'] or a['max_hr']} {word}"
    out.append(time)
    if a["zones"]:
        out.append(f"Zones 1–5: {dev.zones_text(a['zones'])}  {dev.zones_bar(a['zones'])}")
    if a["sets_n"]:
        sets = f"Sets on the watch: {a['sets_n']}"
        if a["avg_rest_s"] is not None:
            sets += f" · rest {dev.clock(a['avg_rest_s'])} on average"
            if a["planned_rest_s"] is not None:
                sets += f" (planned {dev.clock(a['planned_rest_s'])})"
        out.append(sets)
    effects = [
        f"{value:.1f} {word}"
        for value, word in ((a["aerobic_te"], "aerobic"), (a["anaerobic_te"], "anaerobic"))
        if value is not None
    ]
    if effects:
        out.append("Training effect: " + ", ".join(effects))
    if a["kcal"] is not None:
        out.append(kcal_text(a["kcal"]))
    return out


def summary(
    a: dict[str, Any], session: tuple[str, str] | None, candidates: Sequence[dict[str, Any]]
) -> tuple[str, Keyboard]:
    """The reply and its buttons. ``session``: (date, name) of the session it stands next to;
    ``candidates``: sessions to choose from when it stands next to none."""
    out = lines(a)
    if a.get("duplicate"):
        out.append(texts.WATCH_HAVE_IT)
    aid = a["id"]
    delete: texts.Button = (texts.WATCH_DELETE, f"wt:d:{aid}")
    choose: list[list[texts.Button]] = [
        [(session_text(c["date"], c["name"])[:60], f"wt:m:{aid}:{c['workout_id']}")]
        for c in candidates
    ]
    if session is not None:
        out.append(f"Next to: {session_text(*session)}")
        return "\n".join(out), texts.keyboard([(texts.WATCH_NOT_THIS, f"wt:x:{aid}"), delete])
    if a["sport"] != dev.STRENGTH:
        out.append(texts.WATCH_NOT_STRENGTH)
        return "\n".join(out), texts.keyboard([delete])
    if a["match"] == "manual":  # the member said "not this one": the others are still offered
        out.append(texts.WATCH_ON_ITS_OWN)
        return "\n".join(out), texts.keyboard(*choose, [delete])
    if choose:
        out.append(texts.WATCH_WHICH)
        none: texts.Button = (texts.WATCH_NONE_OF_THESE, f"wt:x:{aid}")
        return "\n".join(out), texts.keyboard(*choose, [none, delete])
    out.append(texts.WATCH_NO_SESSION)
    return "\n".join(out), texts.keyboard([delete])
