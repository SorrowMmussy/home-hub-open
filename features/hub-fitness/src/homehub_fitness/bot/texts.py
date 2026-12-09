"""What the bot says. English; HTML with every dynamic piece escaped.

A consent text changes only with a new version: a member's row records the version they agreed
to (:data:`CONSENTS`, never rewritten). A Telegram-only member reads :data:`CONSENT` (data goes 30
days after leaving); a linked Hub login reads the Hub variant (data stays in the Hub), the owner
their own (/forget is off for them), so nobody reads a rule that is not theirs.
Buttons carry ``"<verb>:<id>"`` only (64 bytes at most).
"""

from collections.abc import Sequence
from html import escape
from typing import Any

CONSENT_VERSION = "2026-12"  # Telegram-only members (join.py)
HUB_CONSENT_VERSION = "2026-12-hub"  # a linked Hub login (/link); String(12) in the row
OWNER_CONSENT_VERSION = "2026-12-own"  # the owner (/link)

Button = tuple[str, str]  # (label, callback data) or (label, "url:https://...")


def esc(text: str | None) -> str:
    return escape(text or "", quote=False)


def name_of(display_name: str | None, member_id: int | None = None) -> str:
    """A member's name for a message, escaped; a fallback when they have none."""
    if display_name:
        return esc(display_name)
    return f"member {member_id}" if member_id is not None else "there"


def keyboard(*rows: Sequence[Button]) -> dict[str, Any]:
    out: list[list[dict[str, str]]] = []
    for row in rows:
        line = []
        for label, action in row:
            if action.startswith("url:"):
                line.append({"text": label, "url": action[4:]})
            else:
                if len(action.encode()) > 64:
                    raise ValueError("callback data is at most 64 bytes")
                line.append({"text": label, "callback_data": action})
        out.append(line)
    return {"inline_keyboard": out}


def start_url(bot_username: str | None, payload: str = "join") -> str:
    return f"https://t.me/{bot_username or 'bot'}?start={payload}"


_CONSENT_HEAD = """<b>Before you join</b>
• I save what you send me to log: lifts, body weight, journal notes, progress photos and your \
answers when I build your plan.
• Your weight, journal and photos stay private. I never post them in the group.
• Journal notes and photos are stored encrypted. The person who runs this bot runs the server \
and could technically access the data.
• Telegram can see what you send here and in the group.
• Nothing goes to an AI service unless you switch that on yourself (/privacy).
"""
_CONSENT_TAIL = "\n• The numbers are general guidance, not medical advice. Adults only."

CONSENT = (
    _CONSENT_HEAD
    + "• /export sends you everything I hold about you. /forget deletes it for good. If you leave "
    "the group, your data is deleted after 30 days." + _CONSENT_TAIL
)
HUB_CONSENT = (
    _CONSENT_HEAD
    + "• /export sends you everything I hold about you. /forget deletes it for good, here and in "
    "the Hub. You have a Hub login: if you leave the group, your data stays in the Hub until you "
    "use /forget." + _CONSENT_TAIL
)
OWNER_CONSENT = (
    _CONSENT_HEAD
    + "• /export sends you everything I hold about you. You are the owner: your fitness data "
    "stays in the Hub, so /forget is off for you." + _CONSENT_TAIL
)
CONSENTS = {
    CONSENT_VERSION: CONSENT,
    HUB_CONSENT_VERSION: HUB_CONSENT,
    OWNER_CONSENT_VERSION: OWNER_CONSENT,
}


def consent_version(*, hub: bool, owner: bool) -> str:
    """The consent a member reads: the owner's, a Hub login's or the Telegram-only one."""
    if owner:
        return OWNER_CONSENT_VERSION
    return HUB_CONSENT_VERSION if hub else CONSENT_VERSION


ASK_PRS = "Announce my records in the group?\n<i>Only the line “PR!”, never your weight.</i>"
ASK_SUMMARY = "Include me in the weekly group summary?\n<i>Sessions and records only.</i>"


def greet(name: str | None) -> str:
    return f"Hi {name_of(name)}. I log workouts for people who opt in. Open me in private to join."


def consent_buttons() -> dict[str, Any]:
    return keyboard([("I agree", "join:ok"), ("No thanks", "join:no")])


def ask_buttons(verb: str, step: str) -> dict[str, Any]:
    """Two explicit answers, none chosen in advance: ``<verb>:<step>1`` and ``<verb>:<step>0``."""
    return keyboard([("Yes", f"{verb}:{step}1"), ("No", f"{verb}:{step}0")])


def yes_no(flag: bool) -> str:
    return "yes" if flag else "no"


def joined(announce: bool, summary: bool) -> str:
    return (
        "Thanks. Your answers: records announced: "
        f"{yes_no(announce)}, weekly summary: {yes_no(summary)} (change them with /privacy).\n"
        "The owner approves new members; I will tell you here."
    )


NOT_IN_GROUP = "Ask the owner to add you to the group first, then send /start again."
NO_THANKS = "OK. Nothing was saved."
ALREADY_MEMBER = "You are already a member. /help shows what I can do."
WAITING = "The owner has not approved you yet. I will tell you here."
DONE = "Done."
EXPIRED_BUTTON = "This button has expired."
NOT_YOURS = "This button is not for you."
OWNER_ONLY = "Only the owner can do that."
PRIVATE_ONLY = "Send that to me in a private chat."
FAILED = "That did not work, nothing was saved."
SLOW_DOWN = "Slow down a little: I skip messages for a while."
HINT_STRANGER = "Hi. Ask the owner to add you to the group, then send /start."
HINT_MEMBER = "I did not understand that. /help shows what I can do."
LIMITED = "You left the group. You can still /export your data or /forget it."
SENT_PRIVATE = "Sent you a private message."
OPEN_PRIVATE = "Open me in a private chat for that."
EXPORT_LIMIT = "Two exports a day at most. Try again tomorrow."
CODE_IN_GROUP = (
    "Never post a link code in a group: that code is void now. Make a new one in the Hub."
)
CODE_WRONG = "That code is wrong, used or older than 10 minutes. Make a new one in the Hub."
CODE_TRIES = "Too many wrong codes. Try again in an hour."
CODE_USAGE = "Send /link and the 9-digit code from the Hub (Fitness → Profile → Telegram)."
# The Hub has no delete button yet: the owner's data is the Hub's, and /export
# still works for them.
OWNER_FORGETS_IN_HUB = (
    "You are the owner, so /forget is off for you: your fitness data belongs to the Hub. "
    "/export still sends you all of it."
)
FORGET_CANCELLED = "Kept. Nothing was deleted."
FORGOTTEN = "Done. Everything I held about you is deleted. Goodbye."
HERE_DONE = "I answer in this group from now on."
HERE_ALREADY = "I already answer in this group."
ADDED_BY_OWNER = "Hi. I stay quiet here until the owner sends /here."
APPROVE_USAGE = "Reply to the person's message with /{cmd}, or send /{cmd} and their member id."


def linked(owner: bool) -> str:
    """After ``/link``: a Hub login, so the Hub variant of the consent (never the 30-day rule)."""
    who = "You are the owner." if owner else "Your Hub login and this Telegram are one member now."
    return f"Linked. {who}\n\n{CONSENTS[consent_version(hub=True, owner=owner)]}"


def forget_first(linked_to_hub: bool) -> str:
    where = " This deletes your fitness data in the Hub too." if linked_to_hub else ""
    return f"Delete everything I hold about you?{where}"


FORGET_SECOND = "Last check: this cannot be undone. Delete for good?"


def help_text(status: str | None, owner: bool) -> str:
    if status is None:
        return "I log workouts for the group. Ask the owner to add you, then send /start.\n" + (
            "/link CODE: link your Hub login"
        )
    if status == "pending":
        return f"{WAITING}\n/forget: delete your request"
    if status in ("left", "removed"):
        return LIMITED
    lines = [
        "Log here or in the group: <code>bench 100x5</code> · <code>squat 3x5 @ 140</code> · "
        "<code>82.4 kg</code> · <code>journal: slept well</code> · a photo with the caption "
        "<code>progress</code>",
        "/setup: your targets, gym program and meal plan (again: change your answers)",
        "/today, /program, /plan, /shop, /targets: yours, in private",
        "/program new, /plan new: make a new one (with Undo)",
        "/swap: do another exercise from now on (a new program keeps it) · /swaps: the list",
        "/level: Beginner, Intermediate or Advanced",
        "/how: how to do an exercise (picture, steps, video): tap one of yours, look by muscle, "
        "or type <code>how squat</code>; spelling does not have to be right · /credits: the "
        "pictures",
        "/keys: the four keys at the bottom of this chat (How-to, Today, Program, Progress); "
        "/keys off hides them",
        "/tomorrow: tomorrow's session the evening before, at your own time (off until you "
        "switch it on)",
        "/email: tomorrow's session by email too (the owner approves it first)",
        "/progress: your strength, sets per muscle, weeks as planned and effort",
        '/recap: a private recap each Monday, and "how hard was it?" after a session '
        "(both off until you switch them on)",
        "/undo: take back your last log (24 hours)",
        "/journal, /records, /photos: yours, in private",
        "/watch: send me your watch's .fit file: time, heart rate and real rest land next to "
        "that day's session (off until you say yes)",
        "/privacy: what I share in the group, and what I keep from your watch",
        "/export: everything I hold about you, as a file",
        "/forget: delete all of it",
        "/link CODE: link your Hub login",
    ]
    if owner:
        lines += [
            "",
            "Owner: /here (in a group), /approve, /decline, /remove (reply or member id),",
            "/members, /botstatus",
        ]
    return "\n".join(lines)


def activities(n: int) -> str:
    return "1 activity" if n == 1 else f"{n} activities"


def nights(n: int) -> str:
    return "1 night" if n == 1 else f"{n} nights"


def watch_amount(n: int, days: int = 0) -> str:
    """What is kept from the watch: activities, and the nights of the owner's Garmin key
    (a member with nights only read "nothing kept")."""
    parts = ([activities(n)] if n else []) + ([nights(days)] if days else [])
    return " and ".join(parts)


def watch_kept(n: int, days: int = 0) -> str:
    return f"{watch_amount(n, days)} kept" if n or days else "nothing kept"


# Said wherever the kept watch data is counted, once the owner's Garmin key brought nights in:
# the watch text (services/devices.WATCH_CONSENT) names only what a file gives.
WATCH_NIGHTS = (
    "From your Garmin key I also keep each night's sleep, HRV, resting heart rate, Body Battery "
    "and stress (for the line on Today)."
)


def privacy(settings: dict[str, Any], llm: str, watch_n: int = 0, days: int = 0) -> str:
    ai = "off on this bot" if llm == "off" else "off for you (switches come later)"
    watch = "on" if settings.get("watch") else "off"
    return (
        "<b>What I share in the group</b>\n"
        f"Records announced: {yes_no(bool(settings.get('announce_prs')))}\n"
        f"Weekly summary: {yes_no(bool(settings.get('weekly_summary')))}\n"
        f"AI reading: {ai}\n"
        "Your weight, journal and photos are never shared.\n\n"
        "<b>What I keep from your watch</b>\n"
        f"Watch data: {watch} · {watch_kept(watch_n, days)} (/watch explains it; never shared)"
        + (f"\n{WATCH_NIGHTS}" if days else "")
    )


def privacy_buttons(settings: dict[str, Any], watch_n: int = 0) -> dict[str, Any]:
    def label(key: str, text: str) -> str:
        return f"{text}: {'on' if settings.get(key) else 'off'}"

    rows: list[list[Button]] = [
        [(label("announce_prs", "Records"), "priv:announce_prs")],
        [(label("weekly_summary", "Summary"), "priv:weekly_summary")],
        [(label("watch", "Watch data"), "priv:watch")],
    ]
    if watch_n:
        rows.append([(WATCH_DELETE_ALL, "wt:da")])
    return keyboard(*rows)


def forget_buttons(step: int) -> dict[str, Any]:
    yes = "Yes, delete everything" if step == 1 else "Delete for good"
    return keyboard([(yes, f"forget:{step}"), ("Cancel", "forget:x")])


def export_caption(photos: int = 0) -> str:
    more = f" Your {photos} progress photos come back with /photos." if photos else ""
    return f"Everything I hold about you, as JSON.{more}"


def ask_approve(name: str | None, username: str | None, member_id: int, back: bool) -> str:
    who = name_of(name, member_id)
    handle = f" @{esc(username)}" if username else ""
    what = "is back in the group" if back else "wants to join"
    return f"{who}{handle} (id {member_id}) {what}. Approve?"


def approve_buttons(member_id: int) -> dict[str, Any]:
    return keyboard([("Approve", f"approve:{member_id}"), ("Decline", f"decline:{member_id}")])


def owner_did(action: str, name: str | None, member_id: int) -> str:
    return f"{action} {name_of(name, member_id)} (id {member_id})."


NOTICE_TEXT = {
    "approved": "You are in. /help shows what I can do.",
    "declined": "The owner did not approve your request. Nothing is kept.",
    "removed": (
        "The owner removed you from the fitness group. For 30 days you can still /export your "
        "data or /forget it; then it is deleted."
    ),
    "left": (
        "You left the group. For 30 days you can still /export your data or /forget it; then it "
        "is deleted."
    ),
    # email
    "email_approved": (
        "The owner approved email for you. I am mailing you a 6-digit code: type it here."
    ),
    "email_declined": "The owner did not approve email for you. Your address is deleted.",
    "email_bounced": (
        "Mail to your address did not arrive, so I stopped the mails. /email sets a new "
        "address; /tomorrow sends tomorrow's workout here instead."
    ),
}
# A Hub login's data stays in the Hub (services/group.py: _delete_after), so no 30 days for them.
LEFT_HUB = "You left the group. Your data stays in the Hub; /forget deletes it here and there."
REMOVED_HUB = (
    "The owner removed you from the fitness group. Your data stays in the Hub; /forget deletes "
    "it here and there."
)
HUB_NOTICE_TEXT = {"left": LEFT_HUB, "removed": REMOVED_HUB}


def member_line(m: dict[str, Any]) -> str:
    handle = f" @{esc(m['username'])}" if m.get("username") else ""
    role = " · owner" if m.get("role") == "owner" else ""
    return f"{m['id']} · {name_of(m.get('name'), m['id'])}{handle} · {m['status']}{role}"


def botstatus(
    *,
    username: str | None,
    reads_all: bool,
    chats: int,
    counts: dict[str, int],
    outbox: int,
    llm: str,
) -> str:
    lines = [
        f"@{esc(username or '?')} is running.",
        f"Groups I answer in: {chats}",
        f"Members: {counts.get('active', 0)} active, {counts.get('pending', 0)} waiting, "
        f"{counts.get('left', 0) + counts.get('removed', 0)} leaving",
        f"Outbox waiting: {outbox}",
        f"AI reading: {llm}",
    ]
    if not reads_all:
        lines.append(
            "⚠️ Privacy mode is on: I see only commands in groups. BotFather → /setprivacy → "
            "Disable, then remove me from the group and add me again."
        )
    return "\n".join(lines)


# --- logging ------------------------------------------------------------------------

NEED_SETUP = "Two minutes of setup first: /setup"
UNDO = "Undo"
UNDONE = "Undone."
UNDONE_EDIT = "Undone: the edited message no longer reads as a log."
NOTHING_TO_UNDO = "Nothing of yours to undo from the last 24 hours."
JOURNAL_SAVED = "Saved in your journal."
JOURNAL_LIMIT = "20 journal notes a day at most. Try again tomorrow."
NONE_OF_THESE = "None of these"
ASK_CANCELLED = "OK, nothing from that message was saved."
ASK_CANCELLED_JOURNAL = "OK. Only the journal note from that message was saved."
NO_JOURNAL = "No journal notes yet. Send me <code>journal: …</code>"
NOT_OPENED = "(this note cannot be opened)"
NO_RECORDS = "No records yet: they start after your first finished session."
SET_LIMIT = "That session is full: 50 sets of one exercise at most."
PHOTO_ASK = "Save this as a progress photo? Only you will see it."
PHOTO_SAVE = "Save as progress photo"
PHOTO_SKIP = "Ignore"
PHOTO_SAVED = "Saved as a progress photo. Only you see it: /photos"
PHOTO_SKIPPED = "OK, not saved."
PHOTO_FILE = "Send it as a photo, not as a file: I do not open files."
PHOTO_TOO_BIG = "That photo is too big: 5 MB at most."
PHOTO_LIMIT = "10 photos a day at most. Try again tomorrow."
PHOTO_FULL = "You have 300 progress photos, the most I keep."
PHOTO_GONE = "Photo not available."
NO_PHOTOS = "No progress photos yet. Send me one with the caption <code>progress</code>."
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def short_date(day: Any) -> str:
    """ "30 Nov" (no year: notes and records are recent)."""
    return f"{day.day} {MONTHS[day.month - 1]}"


def undo_buttons(action_id: int) -> dict[str, Any]:
    return keyboard([(UNDO, f"undo:{action_id}")])


def pick_buttons(action_id: int, labels: Sequence[str]) -> dict[str, Any]:
    rows = [[(label[:60], f"pick:{action_id}:{n}")] for n, label in enumerate(labels)]
    return keyboard(*rows, [(NONE_OF_THESE, f"pick:{action_id}:x")])


def photo_buttons(action_id: int) -> dict[str, Any]:
    return keyboard([(PHOTO_SAVE, f"psave:{action_id}"), (PHOTO_SKIP, f"pskip:{action_id}")])


def photos_missing(n: int) -> str:
    return "1 photo is not available." if n == 1 else f"{n} photos are not available."


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def weekly_summary(rows: Sequence[tuple[str, int, int]]) -> str:
    """ "Ann: 4 sessions, 2 PRs" per member, already sorted. Never weight or kcal."""
    lines = [
        f"{name_of(name)}: {plural(n, 'session')}, {plural(prs, 'PR')}" for name, n, prs in rows
    ]
    return "<b>This week</b>\n" + "\n".join(lines)


# --- programs and meal plans ----------------------------------------------------

WORKING = "Working on it…"
GENERATE_LIMIT = "10 new plans or programs a day at most. Try again tomorrow."
SETUP_READY = "<b>Done: your plan is ready.</b>"
SETUP_NEXT = (
    "Your gym program and this week's meals are above. Any time: /today, /program, /plan, "
    "/shop, /targets. /setup changes your answers."
)
SETUP_UNCHANGED = "Nothing changed."
SAVED = "Saved."
TARGETS_SAME = "Your daily targets stay the same."
PROGRAM_OUTDATED = (
    "Your training answers changed: /program new makes a new program from next Monday."
)
NO_PROGRAM = "No gym program yet: /program new makes one."
PROGRAM_HOW_HINT = "Tap an exercise to see how to do it."
PROGRAM_GONE = "Your program is different now. /program shows it as it is."


def no_plan(next_week: bool = False) -> str:
    more = " next" if next_week else ""
    return f"No meal plan for that week yet: /plan new{more} makes one."


NO_MEALS_THAT_DAY = "No meals planned that day."
MEAL_GONE = "This meal is not in your plan any more."
PLAN_UNDONE = "Undone: your earlier meal plan is back."
PROGRAM_UNDONE = "Undone: your earlier program is back. /program shows it."
CHANGED_SINCE = "It changed since then; nothing was undone."


def open_private_for(command: str) -> str:
    return f"Open me in a private chat first (the button), then send /{command} there."


def new_targets(kcal: str, protein: str) -> str:
    return f"New daily targets: {kcal} · {protein} protein. /plan new makes a meal plan for them."


# --- swaps and the level -------------------------------

SWAP_WHICH_DAY = "<b>Swap an exercise</b>\nWhich day?"
SWAP_ALL_DAYS = "← Days"
SWAP_KEEP = "Keep it"
SWAP_KEPT = "OK, nothing was swapped."
SWAP_NONE = "Nothing else of that kind fits your equipment and level."
SWAP_GONE = "Your program is different now. /swap shows it as it is."
SWAP_UNDO_LATE = "Undo works for 24 hours. /swap changes it again."
NO_SWAPS = "No remembered swaps yet. /swap changes an exercise from now on."
SWAPS_HEAD = "<b>Remembered swaps</b>\nA new program keeps these."


def lower(name: str) -> str:
    """An exercise name inside a sentence, escaped: "bench press"."""
    return esc(name.lower())


def swap_which_exercise(day: str) -> str:
    return f"<b>{esc(day)}</b>\nWhich exercise do you want to swap?"


def swap_ask(
    name: str, day: str, same: Sequence[str], muscle: Sequence[str], hidden: Sequence[str]
) -> str:
    """The options of one exercise: same movement first, then same muscle."""
    lines = [f"<b>Swap {lower(name)}</b> ({esc(day)}) for:"]
    if same:
        lines.append("Same movement: " + ", ".join(lower(n) for n in same))
    if muscle:
        lines.append("Same muscle: " + ", ".join(lower(n) for n in muscle))
    if hidden:
        lines.append(
            "<i>Not offered, you swapped them away: "
            + ", ".join(lower(n) for n in hidden)
            + " (/swaps)</i>"
        )
    lines.append("From now on: a new program keeps your choice. Your logs do not change.")
    return "\n".join(lines)


def swap_buttons(action_id: int, labels: Sequence[str]) -> dict[str, Any]:
    rows = [[(label[:60], f"swp:{action_id}:{n}")] for n, label in enumerate(labels)]
    return keyboard(*rows, [(SWAP_KEEP, f"swp:{action_id}:x")])


def swapped(old: str, new: str, kept_days: Sequence[str]) -> str:
    text = f"Swapped {lower(old)} → {lower(new)}, from now on."
    if kept_days:
        days = ", ".join(esc(d) for d in kept_days)
        text += f"\n{esc(old)} stays in {days}: {lower(new)} is already there."
    return text


def swap_undo_buttons(action_id: int) -> dict[str, Any]:
    return keyboard([(UNDO, f"swu:{action_id}")])


def swap_undone(old: str) -> str:
    return f"Undone: {lower(old)} is back in your program."


def swaps_list(items: Sequence[tuple[str, str]]) -> str:
    """ "Bench press → dumbbell bench press" per remembered swap."""
    lines = [f"• {esc(old)} → {lower(new)}" for old, new in items]
    return SWAPS_HEAD + "\n" + "\n".join(lines)


def swap_forgotten(name: str) -> str:
    """A button answer: plain text, not HTML."""
    return f"Forgotten: {name.lower()} can be offered again. Your program stays as it is."


LEVEL_SAME = "That is your level already."
LEVEL_EXERCISES = {
    "new": "beginner exercises only",
    "some": "exercises up to intermediate",
    "experienced": "all exercises",
}


def level_text(word: str, help_lines: Sequence[tuple[str, str]]) -> str:
    """``/level``: the member's level and the three choices with their help lines."""
    lines = [f"<b>Your training level: {esc(word)}</b>"]
    lines += [f"• <b>{esc(label)}</b>: {esc(text)}" for label, text in help_lines]
    lines.append("Your own call. It decides the exercises and sets of a new program.")
    return "\n".join(lines)


def level_buttons(levels: Sequence[tuple[str, str]], current: str) -> dict[str, Any]:
    row = [(("✓ " if level == current else "") + label, f"lvl:{level}") for level, label in levels]
    return keyboard(row)


def level_changed(
    word: str, level: str, sets: Sequence[int], band: tuple[int, int], max_days: int | None
) -> str:
    """What a new program gets at this level, and that nothing changes until the member asks."""
    lines = [
        f"<b>Level: {esc(word)}</b>",
        f"A new program gets {LEVEL_EXERCISES.get(level, 'exercises for your level')}, "
        f"{'/'.join(str(n) for n in sets)} sets (main/second/small lifts) and "
        f"{band[0]} to {band[1]} sets a muscle a week.",
    ]
    if max_days is not None:
        lines.append(f"At most {max_days} lifting days; more chosen days become walks.")
    lines.append(
        "Your current program stays as it is. /program new makes one for this level from next "
        "Monday; your swaps are kept."
    )
    return "\n".join(lines)


# The command menu. In a private chat the six a member needs most come
# first, /how at the top; a group gets a short list (everything else is answered in private).
COMMANDS = (
    ("how", "How to do an exercise"),
    ("program", "Your gym program"),
    ("today", "Today's meals and workout"),
    ("tomorrow", "Tomorrow's workout, the evening before"),
    ("progress", "Your strength, sets and effort"),
    ("help", "What I can do"),
    ("setup", "Your targets, program and meal plan"),
    ("plan", "This week's meals"),
    ("shop", "This week's shopping list"),
    ("targets", "Your daily targets"),
    ("swap", "Swap an exercise from now on"),
    ("swaps", "Your remembered swaps"),
    ("level", "Your training level"),
    ("email", "Tomorrow's workout by email too"),
    ("recap", "The Monday recap and the effort question"),
    ("credits", "Who drew the pictures"),
    ("undo", "Take back your last log"),
    ("journal", "Your last journal notes"),
    ("records", "Your best lifts"),
    ("photos", "Your progress photos"),
    ("watch", "Your watch's file next to a session"),
    ("keys", "The shortcut keys at the bottom"),
    ("privacy", "What I share and keep"),
    ("export", "Everything I hold about you"),
    ("forget", "Delete all of it"),
    ("link", "Link your Hub login"),
    ("start", "Join the fitness group"),
)
PRIVATE_COMMANDS = COMMANDS
GROUP_COMMANDS = (
    ("help", "What I can do"),
    ("undo", "Take back your last log"),
    ("how", "How to do an exercise (in our private chat)"),
    ("start", "Join the fitness group"),
)
PRIVATE_SCOPE = {"type": "all_private_chats"}
GROUP_SCOPE = {"type": "all_group_chats"}

# Exercise cards and the way to them without typing a name:
# the picker, "Did you mean", the group's one button, the keys.
HOW_WHICH = "Which one?"
HOW_DID_YOU_MEAN = "Did you mean…"
HOW_ALL = "All exercises"
HOW_TITLE = "<b>How to do an exercise</b>"
HOW_TAP = "Tap an exercise: picture, steps, video."
HOW_TYPE = "Or type it: <code>how squat</code>"
HOW_UNKNOWN = "I don't know that exercise. Pick one here, or try other words."
CREDITS_UNKNOWN = "I don't know that exercise. Try <code>/credits squat</code>."
HOW_NO_PROGRAM = "No gym program yet (/setup makes one). Every exercise, by muscle:"
HOW_BY_MUSCLE, HOW_SEARCH = "By muscle", "🔎 Search"
HOW_TODAY, HOW_WEEK = "Today", "This week"
HOW_MUSCLES_TITLE = "<b>By muscle</b>"
HOW_MUSCLES_BACK = "← Muscles"
HOW_BACK = "← Back"
HOW_PREV, HOW_NEXT = "◀ Prev", "Next ▶"
HOW_SEARCH_TEXT = (
    "<b>Search</b>\n"
    "Type <code>how</code> and a few letters of the name, in English or Lithuanian:\n"
    "<code>how squat</code> · <code>how bench</code> · <code>how lat pull</code> · "
    "<code>how pritupimai</code>\n"
    "Spelling does not have to be right. A muscle works too: <code>how chest</code>."
)
HOW_IN_GROUP = "How-tos are in our private chat, so the group stays quiet."
HOW_OPEN_PRIVATE = "Open in private chat"
HOW_SLOW = "That was a lot of taps. Give me a minute."
HOW_SLOW_TEXT = "That was a lot of cards. Give me a minute, then ask again."
REST_TODAY = "Rest day today."

# The four keys at the bottom of the private chat (a reply keyboard; never in a group). Each is
# its command: the router reads the key's text as that command.
KEYS = (("How-to", "how"), ("Today", "today"), ("Program", "program"), ("Progress", "progress"))
KEYS_INTRO = (
    "New: four keys at the bottom of this chat: <b>How-to</b>, <b>Today</b>, <b>Program</b>, "
    "<b>Progress</b>. One tap each, no typing. /keys off hides them."
)
KEYS_ON = "The keys are at the bottom of this chat. /keys off hides them."
KEYS_OFF = "Hidden. /keys brings them back."
KEYS_USAGE = "Try <code>/keys</code> (show them) or <code>/keys off</code> (hide them)."


def reply_keyboard() -> dict[str, Any]:
    """The four keys, two a row. Not ``is_persistent``: it stays until removed, and the member
    can fold it away with Telegram's own keyboard button."""
    labels = [label for label, _ in KEYS]
    rows = [[{"text": t} for t in labels[n : n + 2]] for n in range(0, len(labels), 2)]
    return {"keyboard": rows, "resize_keyboard": True}


REMOVE_KEYBOARD: dict[str, Any] = {"remove_keyboard": True}


def how_position(where: str, n: int, of: int) -> str:
    """ "Upper A · 2 of 6": where a card stands in the list it was opened from."""
    return f"{esc(where)} · {n} of {of}"


# Tomorrow's workout
TOMORROW_USAGE = (
    "Try <code>/tomorrow</code> (the settings), <code>/tomorrow 19:30</code>, "
    "<code>/tomorrow off</code>, <code>/tomorrow now</code> or a time zone like "
    "<code>/tomorrow Europe/Riga</code>."
)
TOMORROW_STOPPED = "Stopped: no more previews. /tomorrow turns them on again."
TOMORROW_ASK = (
    "<b>Tomorrow's workout each evening before a training day?</b>\n"
    "The session with sets, reps and target weights, in this chat. Nothing on rest days."
)
TOMORROW_YES, TOMORROW_NO = "Yes, at 18:00", "No"
TOMORROW_LATER = "OK. /tomorrow turns it on any time."
SENT_A_MOMENT_AGO = "I sent that a moment ago: it is just above."
RECAP_USAGE = (
    "Try <code>/recap</code> (the switches), <code>/recap on</code>, <code>/recap off</code> "
    "or <code>/recap now</code> (last week's recap at once)."
)
LEVEL_LATER = "OK, your level stays. /level changes it any time."

# Email. The consent text itself is services/emails.EMAIL_CONSENT
# (the Hub shows the same words).
EMAIL_HEAD = "<b>Tomorrow's workout by email</b>"
EMAIL_OFF_HERE = (
    "Email is not switched on for this bot. Tomorrow's workout comes here in Telegram: /tomorrow"
)
EMAIL_AGREE, EMAIL_NOT_NOW = "I agree", "Not now"
EMAIL_NOT_NOW_DONE = "OK, nothing was saved. /email any time."
EMAIL_TYPE = "Type your email address (just the address, like name@example.com)."
EMAIL_ASKED = "Thanks. The owner approves email first; then I mail you a code to type here."
EMAIL_ASKED_OWNER = "Thanks. I mail you a 6-digit code in a minute: type it here."
EMAIL_SAME = "That is your address already."
EMAIL_CONFIRMED = "<b>Your address is proved.</b> Where should tomorrow's workout come?"
EMAIL_DELETED = "Email stopped. Your address is deleted."
EMAIL_NOTHING = "You have no email set up. /email sets it up."
EMAIL_NEW_CODE = "A new code is on its way. Type it here when it comes."
EMAIL_USAGE = (
    "Try <code>/email</code> (the settings), <code>/email off</code>, or the 6-digit code from "
    "the mail."
)
EMAIL_CHANNELS = {
    "telegram": "Telegram only",
    "email": "Email only",
    "both": "Telegram and email",
}
EMAIL_CHANGE, EMAIL_STOP, EMAIL_RESEND = "Change the address", "Stop email", "Send a new code"
EMAIL_NEW_ADDRESS = "Set a new address"
MAIL_AUTH_FAILED = (
    "Mail: the login was refused (check the app password in HUB_FITNESS_MAIL_PASSWORD_FILE). "
    "Mails pause for 6 hours; a restart tries again at once."
)
TOMORROW_STOPPED_TG = "Stopped in Telegram. The mail still comes; /email stops it."
# The owner's Garmin key: an ended key is told once; a pulled session is introduced.
GARMIN_KEY_EXPIRED = (
    "Garmin: your Personal API key no longer works (it ended, or it was deleted). Make a new "
    "one at connect.garmin.com (Settings, Personal API) and put it in the file HUB_FITNESS_"
    "GARMIN_KEY_FILE names. Until then I pull nothing; sending the watch file still works."
)
GARMIN_PULLED = "<i>From Garmin Connect</i>"


def email_waiting(masked: str) -> str:
    return f"{EMAIL_HEAD}\nWaiting for the owner to approve email for {esc(masked)}."


def email_code(masked: str) -> str:
    return (
        f"{EMAIL_HEAD}\nType the 6-digit code I mailed to {esc(masked)} (it works for 30 minutes)."
    )


def email_active(masked: str, preview: str) -> str:
    where = {
        "email": "by email only",
        "both": "in Telegram and by email",
        "telegram": "in Telegram only",
    }.get(preview, "nowhere yet: pick below")
    return f"{EMAIL_HEAD}\nOn for {esc(masked)}. Tomorrow's workout comes {where}."


def email_stopped(masked: str) -> str:
    return f"{EMAIL_HEAD}\nMail to {esc(masked)} stopped: it did not arrive."


def email_ask(name: str | None, username: str | None, member_id: int, masked: str) -> str:
    """To the owner: a member wants tomorrow's workout by email (the masked address only)."""
    who = name_of(name, member_id)
    handle = f" @{esc(username)}" if username else ""
    return (
        f"{who}{handle} (id {member_id}) asks for tomorrow's workout by email too: "
        f"{esc(masked)}. Approve?"
    )


def email_buttons(member_id: int, stamp: int) -> dict[str, Any]:
    """``stamp``: when the member asked (epoch seconds). A press on an older notice than the
    member's latest request is refused: the owner approves what the notice showed."""
    return keyboard(
        [("Approve", f"em:ok:{member_id}:{stamp}"), ("Decline", f"em:no:{member_id}:{stamp}")]
    )


EMAIL_REQUEST_CHANGED = "This request changed since; the newer one is in this chat."


# Watch files. The consent text itself is the service's
# (``services/devices.WATCH_CONSENT``): the Hub shows the same words.
WATCH_HEAD = "<b>Your watch's file</b>"
WATCH_HOW = (
    "1. Open connect.garmin.com in a browser and open the activity.\n"
    "2. Tap the gear at the top right, then Export File (older pages say Export Original).\n"
    "3. Send me what it saves, as a file (not forwarded): a .zip or a .fit, 8 MB at most.\n"
    "4. I put its time, heart rate, zones and real rest next to that day's session."
)
WATCH_YES = "Yes, keep it"
WATCH_NO = "No"
WATCH_ON = "Watch data is on. /privacy switches it off."
WATCH_ON_SEND = "Watch data is on. Send me the file (/watch says how). /privacy switches it off."
WATCH_NOT_KEPT = "OK, nothing was kept."
WATCH_OFF = "Watch data is off. What I kept stays until you delete it."
WATCH_OFF_EMPTY = "Watch data is off. Nothing is kept."
WATCH_DELETE_ALL = "Delete my watch data"
WATCH_NOTHING = "I keep no watch data of yours."
WATCH_LIMIT = "10 watch files a day at most. Try again tomorrow."
WATCH_NOT_THIS = "Not this session"
WATCH_NONE_OF_THESE = "None of these"
WATCH_DELETE = "Delete"
WATCH_DELETED = "Deleted: that watch activity is gone."
WATCH_HAVE_IT = "<i>I had this one already.</i>"
WATCH_WHICH = "Which session is this?"
WATCH_NO_SESSION = "No logged session that day yet: it lands next to it when you log one."
WATCH_ON_ITS_OWN = "Kept on its own: not next to any session."
WATCH_NOT_STRENGTH = "Kept on its own: only strength sessions get a watch block."
WATCH_REFUSED = {
    "too_big": "That file is too big: 8 MB at most.",
    "not_fit": "That is not a watch file. I read .fit files, and the .zip Garmin Connect exports.",
    "damaged": "I could not read that file: it looks damaged. Export it again and resend it.",
    "limits": "That file is too long for me to read.",
    "no_session": "That file holds no finished activity (a workout plan or a settings file?).",
    "clock": "That file's date is not a real one, so I cannot place it.",
    "bad_zip": "I could not open that zip. Send the .fit file inside it instead.",
    "zip_entries": "That zip holds more than the activity file. Send the .fit file inside it.",
}


def watch_deleted_all(n: int, days: int = 0) -> str:
    return f"Deleted: {watch_amount(n, days)} from your watch. Nothing of it is left."


def watch_refused(reason: str) -> str:
    return WATCH_REFUSED.get(reason, WATCH_REFUSED["damaged"])


def watch_consent(text: str) -> str:
    return f"{WATCH_HEAD}\n{esc(text)}"


def watch_help(on: bool, n: int, days: int = 0) -> str:
    state = f"Watch data: {'on' if on else 'off'} · {watch_kept(n, days)}."
    tail = " /privacy switches it off." if on else " I ask before I keep the first file."
    extra = f"\n{WATCH_NIGHTS}" if days else ""
    return f"{WATCH_HEAD}\n{WATCH_HOW}\n\n{state}{tail}{extra}"


def consent_buttons_watch(action_id: int) -> dict[str, Any]:
    """Two explicit answers, none chosen in advance. ``action_id`` 0: no file waits."""
    return keyboard([(WATCH_YES, f"wt:y:{action_id}"), (WATCH_NO, f"wt:n:{action_id}")])


# Maxima prices: two bad weeks in a row are told once, to the owner.
PRICES_BLOCKED = "Barbora stopped the check (it answered with a block or a bot check)"
PRICES_FEW = "fewer than half of the pages gave a price (the page layout may have changed)"


def prices_failing(blocked: bool) -> str:
    why = PRICES_BLOCKED if blocked else PRICES_FEW
    return (
        f"Maxima prices: the weekly price check failed two weeks in a row: {why}. Lists use the "
        "estimates again once a fetched price is 14 days old. HUB_FITNESS_PRICE_IMPORT=off "
        "stops the check."
    )
