"""Rate limits and short memories that live in the bot process only.

Nothing here touches the database, so a flood costs no query. A restart forgets it all, which
errs on the member's side: one more greeting, a fresh minute. Every map is bounded, so a flood
from many accounts cannot grow the process without limit. Time is a monotonic clock in seconds.
"""

from collections import OrderedDict, deque
from collections.abc import Callable, Hashable

MEMBER_PER_MINUTE = 20
# Button presses have their own minute: a setup is a quick run of taps and toggles,
# and sharing the 20 messages would pause a fast member mid-setup. The day cap is shared.
PRESSES_PER_MINUTE = 60
MEMBER_PER_DAY = 300
DAILY = {"photo": 10, "journal": 20, "generate": 10, "export": 2, "watch": 10}
# How-to cards. Every message or edit to one chat waits 1.1 s in the
# sender, and the bot handles one update at a time, so a run of taps holds everybody up.
# A card as a new message: 6 a minute a member. A change of the how-to message
# in place (a picker page, Prev, Next, Back): 20 a minute.
CARDS_PER_MINUTE = 6
NAV_PER_MINUTE = 20
STRANGER_PER_MINUTE = 10
LINK_TRIES_PER_HOUR = 5
SLOW_DOWN_EVERY = 3600.0
HINT_EVERY = 600.0
CHAT_MEMBER_TTL = 600.0
MAX_KEYS = 10_000
DAY = 86_400.0


class Bounded[K: Hashable, V]:
    """A dict that forgets its oldest keys beyond ``size``."""

    def __init__(self, size: int = MAX_KEYS) -> None:
        self._d: OrderedDict[K, V] = OrderedDict()
        self._size = size

    def get(self, key: K) -> V | None:
        if key not in self._d:
            return None
        self._d.move_to_end(key)
        return self._d[key]

    def put(self, key: K, value: V) -> None:
        self._d[key] = value
        self._d.move_to_end(key)
        while len(self._d) > self._size:
            self._d.popitem(last=False)

    def pop(self, key: K) -> None:
        self._d.pop(key, None)

    def __len__(self) -> int:
        return len(self._d)


class Window:
    """At most ``limit`` events in any ``span`` seconds."""

    def __init__(self, limit: int, span: float) -> None:
        self.limit = limit
        self.span = span
        self._times: deque[float] = deque()

    def _trim(self, now: float) -> None:
        while self._times and now - self._times[0] >= self.span:
            self._times.popleft()

    def allows(self, now: float) -> bool:
        self._trim(now)
        return len(self._times) < self.limit

    def hit(self, now: float) -> bool:
        """Count one event if there is room; False (nothing counted) when full."""
        if not self.allows(now):
            return False
        self._times.append(now)
        return True


class Limits:
    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._minute: Bounded[int, Window] = Bounded()
        self._presses: Bounded[int, Window] = Bounded()
        self._day: Bounded[int, Window] = Bounded()
        self._kinds: Bounded[tuple[int, str], Window] = Bounded()
        self._cards: Bounded[int, Window] = Bounded()
        self._nav: Bounded[int, Window] = Bounded()
        self._strangers: Bounded[int, Window] = Bounded()
        self._link: Bounded[int, Window] = Bounded()
        self._told: Bounded[int, float] = Bounded()
        self._hints: Bounded[Hashable, float] = Bounded()
        self._greeted: Bounded[int, bool] = Bounded()
        self._in_chat: Bounded[tuple[int, int], tuple[float, bool]] = Bounded()

    def now(self) -> float:
        return self._clock()

    def member(self, tg_id: int) -> str:
        """One message of a member: ``ok``, ``drop``, or ``slow`` (dropped; tell them, hourly)."""
        return self._count(self._minute, MEMBER_PER_MINUTE, tg_id)

    def press(self, tg_id: int) -> str:
        """One button press of a member, as :meth:`member` but with its own minute window."""
        return self._count(self._presses, PRESSES_PER_MINUTE, tg_id)

    def _count(self, minutes: "Bounded[int, Window]", per_minute: int, tg_id: int) -> str:
        now = self.now()
        minute = minutes.get(tg_id) or Window(per_minute, 60.0)
        day = self._day.get(tg_id) or Window(MEMBER_PER_DAY, DAY)
        minutes.put(tg_id, minute)
        self._day.put(tg_id, day)
        if minute.allows(now) and day.allows(now):
            minute.hit(now)
            day.hit(now)
            return "ok"
        last = self._told.get(tg_id)
        if last is None or now - last >= SLOW_DOWN_EVERY:
            self._told.put(tg_id, now)
            return "slow"
        return "drop"

    def stranger(self, tg_id: int) -> bool:
        """Someone with no member row: a few messages a minute, then silence."""
        window = self._strangers.get(tg_id) or Window(STRANGER_PER_MINUTE, 60.0)
        self._strangers.put(tg_id, window)
        return window.hit(self.now())

    def take(self, member_id: int, kind: str) -> bool:
        """One of today's photos, notes, generations, exports or watch files (:data:`DAILY`)."""
        window = self._kinds.get((member_id, kind)) or Window(DAILY[kind], DAY)
        self._kinds.put((member_id, kind), window)
        return window.hit(self.now())

    def card(self, member_id: int) -> bool:
        """One how-to card as a new message (:data:`CARDS_PER_MINUTE`); False: not now."""
        window = self._cards.get(member_id) or Window(CARDS_PER_MINUTE, 60.0)
        self._cards.put(member_id, window)
        return window.hit(self.now())

    def nav(self, member_id: int) -> bool:
        """One change of the how-to message in place (:data:`NAV_PER_MINUTE`); False: not now."""
        window = self._nav.get(member_id) or Window(NAV_PER_MINUTE, 60.0)
        self._nav.put(member_id, window)
        return window.hit(self.now())

    def link_allowed(self, tg_id: int) -> bool:
        window = self._link.get(tg_id)
        return window is None or window.allows(self.now())

    def link_failed(self, tg_id: int) -> None:
        window = self._link.get(tg_id) or Window(LINK_TRIES_PER_HOUR, 3600.0)
        self._link.put(tg_id, window)
        window.hit(self.now())

    def hint_due(self, key: Hashable, every: float = HINT_EVERY) -> bool:
        now = self.now()
        last = self._hints.get(key)
        if last is not None and now - last < every:
            return False
        self._hints.put(key, now)
        return True

    def greet_due(self, tg_id: int) -> bool:
        """The group greeting goes once per person (per process: a restart may greet again)."""
        if self._greeted.get(tg_id):
            return False
        self._greeted.put(tg_id, True)
        return True

    def in_chat(self, chat_id: int, user_id: int) -> bool | None:
        """The cached ``getChatMember`` answer (10 minutes), or None."""
        hit = self._in_chat.get((chat_id, user_id))
        if hit is None or self.now() - hit[0] >= CHAT_MEMBER_TTL:
            return None
        return hit[1]

    def remember_in_chat(self, chat_id: int, user_id: int, member: bool) -> None:
        self._in_chat.put((chat_id, user_id), (self.now(), member))

    def forget_in_chat(self, chat_id: int, user_id: int) -> None:
        self._in_chat.pop((chat_id, user_id))
