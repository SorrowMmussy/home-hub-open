"""What each command and button may do, for whom and where.

``who`` lists the member statuses allowed: ``pending`` may only ``/start`` and
``/forget`` (and read ``/help`` or ``/link`` a Hub login); ``left`` and ``removed`` may only
``/export``, ``/forget`` and ``/email off``, in the private chat; ``active`` may do
everything. ``where`` is ``private``, ``group`` or ``any``; a private-only command in a group
gets a pointer to the private chat. Strangers never get here: the router sends them to the
join path.

A button is pressable for ``max_age`` after its message was sent (24 hours unless said), and
only in a private chat unless its ``where`` is ``any``: the group's messages carry only Undo,
the "which did you mean" choice and the owner's Approve and Decline. A press of any other verb
on a group message (only a crafted one can do that) is answered "expired" and does nothing, so
a member's own settings or files are never drawn into the group. The
swap buttons, the preview's own (``pv``) and the how-to's (``hw``) get 72 hours, because a
preview sent the evening before is older than a day by the session; they check state instead
(the slot is the presser's, the action is the presser's, the preview row is the presser's).
"""

from dataclasses import dataclass
from datetime import timedelta

from homehub_fitness.bot.context import TOO_OLD, ButtonFn, CommandFn
from homehub_fitness.bot.handlers import (
    account,
    admin,
    devices,
    email,
    howto,
    insights,
    join,
    keys,
    logs,
    media,
    photos,
    preview,
    programs,
    swaps,
)

ACTIVE = frozenset({"active"})
EVERYONE = frozenset({"pending", "active", "left", "removed"})


@dataclass(frozen=True)
class Command:
    run: CommandFn
    who: frozenset[str] = ACTIVE
    where: str = "any"


@dataclass(frozen=True)
class Button:
    run: ButtonFn
    who: frozenset[str] = ACTIVE
    max_age: timedelta = TOO_OLD
    where: str = "private"  # or "any": the button is also sent on group messages


COMMANDS: dict[str, Command] = {
    "start": Command(join.start, frozenset({"pending", "active"})),
    "help": Command(account.help_, EVERYONE),
    "link": Command(account.link, frozenset({"pending", "active"})),
    "privacy": Command(account.privacy, ACTIVE, "private"),
    "export": Command(account.export, frozenset({"active", "left", "removed"}), "private"),
    "forget": Command(account.forget, EVERYONE, "private"),
    "here": Command(admin.here, ACTIVE, "group"),
    "approve": Command(admin.approve),
    "decline": Command(admin.decline),
    "remove": Command(admin.remove),
    "members": Command(admin.members_list),
    "botstatus": Command(admin.botstatus),
    "undo": Command(logs.undo),
    "journal": Command(logs.journal_cmd, ACTIVE, "private"),
    "records": Command(logs.records, ACTIVE, "private"),
    "photos": Command(photos.photos_cmd, ACTIVE, "private"),
    # private answers; asked in a group, they are sent privately
    "setup": Command(programs.setup_cmd),
    "today": Command(programs.today_cmd),
    "program": Command(programs.program_cmd),
    "plan": Command(programs.plan_cmd),
    "shop": Command(programs.shop_cmd),
    "targets": Command(programs.targets_cmd),
    # swaps the program remembers, and the level
    "swap": Command(swaps.swap_cmd, ACTIVE, "private"),
    "swaps": Command(swaps.swaps_cmd, ACTIVE, "private"),
    "level": Command(swaps.level_cmd, ACTIVE, "private"),
    # exercise cards and the pictures' credits. /how answers in a group too, with
    # one line and a link to the private chat; /keys: the four keys
    "how": Command(howto.how_cmd),
    "keys": Command(keys.keys_cmd, ACTIVE, "private"),
    "credits": Command(media.credits_cmd, ACTIVE, "private"),
    # tomorrow's workout (asked in a group, the answer is sent privately)
    "tomorrow": Command(preview.tomorrow_cmd),
    # the same session by email (the owner approves each member first)
    # left and removed members may still say /email off
    "email": Command(email.email_cmd, frozenset({"active", "left", "removed"}), "private"),
    # the watch's file (how to export it, the member's switch)
    "watch": Command(devices.watch_cmd, ACTIVE, "private"),
    # the member's own numbers, the Monday recap and the effort question
    "progress": Command(insights.progress_cmd, ACTIVE, "private"),
    "recap": Command(insights.recap_cmd, ACTIVE, "private"),
}

BUTTONS: dict[str, Button] = {
    "join": Button(join.button, EVERYONE, where="any"),  # members are told they are in already
    "share": Button(account.share_button),
    "priv": Button(account.privacy_button),
    "forget": Button(account.forget_button, EVERYONE),
    "approve": Button(admin.approve_button, where="any"),  # they check the owner's role
    "decline": Button(admin.decline_button, where="any"),
    "undo": Button(logs.undo_button, where="any"),  # each checks the action is the presser's
    "pick": Button(logs.pick_button, where="any"),
    "psave": Button(photos.save_button),
    "pskip": Button(photos.skip_button),
    "su": Button(programs.setup_button),  # the open setup step's buttons only
    "pday": Button(programs.day_button),
    "rcp": Button(programs.recipe_button),
    "pundo": Button(programs.undo_button),  # a new plan or program taken back
    "phow": Button(preview.program_how_button, max_age=preview.BUTTON_AGE),  # /program day cards
    "swd": Button(swaps.day_button),  # /swap: a day's exercises
    "sw": Button(swaps.open_button, max_age=swaps.BUTTON_AGE),  # the options of one slot
    "swp": Button(swaps.pick_button, max_age=swaps.BUTTON_AGE),  # take one (the action's owner)
    "swu": Button(swaps.undo_button, max_age=swaps.UNDO_BUTTON_AGE),  # 24 h from the swap
    "swf": Button(swaps.forget_button),  # /swaps: forget one
    "lvl": Button(swaps.level_button),
    "how": Button(howto.pick_button),  # typed words: which of several exercises
    "hw": Button(howto.button, max_age=howto.BUTTON_AGE),  # the picker, the cards, a plan's
    "cred": Button(media.credits_button),  # /credits: which of several exercises
    "pv": Button(preview.button, max_age=preview.BUTTON_AGE),  # a preview's own, and /tomorrow
    "em": Button(email.button),  # /email, and the owner's em:ok / em:no (they check the role)
    "wt": Button(devices.button),  # a watch file: keep it?, which session, delete (one's own)
    "ins": Button(insights.settings_button),  # /recap: the two switches, the recap now
    "eff": Button(insights.effort_button),  # how hard it was (the session's own member)
}
