"""Dependencies between parts (``needs``) and what each blocker holds back.

Pure functions, no database: ``check_needs`` validates a file, ``blockers`` reads the read model.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homehub_tasks.roadmaps.schemas import SyncBody

MAX_KEY = 40


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:MAX_KEY]


class NeedsError(ValueError):
    """A ``needs`` entry names something unknown, or the needs go round in a circle."""


def check_needs(body: "SyncBody") -> None:
    """Refuse unknown keys and cycles. Milestone needs are milestone codes, part needs part keys."""
    codes = {m.code for m in body.milestones}
    milestone_of: dict[str, str] = {}
    graph: dict[str, set[str]] = {}
    for m in body.milestones:
        for p in m.parts:
            milestone_of[p.key or slugify(p.name)] = m.code
    for m in body.milestones:
        for code in m.needs:
            if code not in codes:
                raise NeedsError(f"milestone {m.code} needs {code}: no milestone has that code")
            if code == m.code:
                raise NeedsError(f"milestone {m.code} needs itself")
        for p in m.parts:
            key = p.key or slugify(p.name)
            for other in p.needs:
                if other not in milestone_of:
                    raise NeedsError(f"part {key} needs {other}: no part has that key")
                if other == key:
                    raise NeedsError(f"part {key} needs itself")
    # Graph over parts: own needs plus every part of each needed milestone.
    parts_of: dict[str, list[str]] = {m.code: [] for m in body.milestones}
    for key, code in milestone_of.items():
        parts_of[code].append(key)
    needs_of_m = {m.code: list(m.needs) for m in body.milestones}
    for m in body.milestones:
        for p in m.parts:
            key = p.key or slugify(p.name)
            graph[key] = set(p.needs)
            for code in needs_of_m[m.code]:
                graph[key].update(parts_of[code])
    # Milestone-level cycles (also when the milestones have no parts yet).
    cycle = _find_cycle({c: set(n) for c, n in needs_of_m.items()})
    if cycle:
        raise NeedsError("milestone needs go in a circle: " + " → ".join(cycle))
    cycle = _find_cycle(graph)
    if cycle:
        raise NeedsError("part needs go in a circle: " + " → ".join(cycle))


def _find_cycle(graph: Mapping[str, set[str]]) -> list[str] | None:
    white, grey, black = 0, 1, 2
    color = dict.fromkeys(graph, white)
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        color[node] = grey
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if color.get(nxt, black) == grey:
                return [*stack[stack.index(nxt) :], nxt]
            if color.get(nxt) == white:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        color[node] = black
        return None

    for node in sorted(graph):
        if color[node] == white:
            found = visit(node)
            if found:
                return found
    return None


# --------------------------------------------------------------------------- held back


@dataclass
class Node:
    """What the calculation needs to know of one part."""

    key: str
    milestone: str
    done: int  # items done (or 1 for a done part without items)
    total: int  # items counted (parts with 0 items count as 1)
    finished: bool
    stuck: bool
    needs: list[str] = field(default_factory=list)


@dataclass
class Blocker:
    key: str
    held: list[str]  # part keys, in roadmap order
    held_items: int
    own_items: int


@dataclass
class Breakdown:
    total: int
    done: int
    blocked: int
    held_back: int
    free: int


@dataclass
class Result:
    blocked: set[str]
    held_by: dict[str, list[str]]  # part key → blocker keys, in roadmap order
    blockers: list[Blocker]  # most items held back first
    total: Breakdown
    by_milestone: dict[str, Breakdown]


def blocked_keys(nodes: Iterable[Node], decided: Iterable[str | None]) -> set[str]:
    """Blocked directly: not finished, and stuck or with an open decision."""
    asked = set(decided)
    return {n.key for n in nodes if not n.finished and (n.stuck or n.key in asked)}


def analyse(
    nodes: list[Node], milestone_needs: Mapping[str, Iterable[str]], decided: Iterable[str | None]
) -> Result:
    """Blocked directly = stuck or has an open decision; held back = needs reach a blocked part.

    Done parts break a chain: a part that is finished does not hold anything back.
    """
    by_key = {n.key: n for n in nodes}
    order = {n.key: i for i, n in enumerate(nodes)}
    parts_of: dict[str, list[str]] = {}
    for n in nodes:
        parts_of.setdefault(n.milestone, []).append(n.key)
    blocked = blocked_keys(nodes, decided)

    def deps(n: Node) -> set[str]:
        out = {k for k in n.needs if k in by_key}
        for code in milestone_needs.get(n.milestone, ()):
            out.update(parts_of.get(code, ()))
        out.discard(n.key)
        return out

    edges = {n.key: deps(n) for n in nodes}
    held_by: dict[str, set[str]] = {}
    for n in nodes:
        if n.finished or n.key in blocked:
            continue
        seen: set[str] = set()
        todo = list(edges[n.key])
        found: set[str] = set()
        while todo:
            k = todo.pop()
            if k in seen:
                continue
            seen.add(k)
            dep = by_key[k]
            if dep.finished:
                continue
            if k in blocked:
                found.add(k)
            # A blocked part's own needs still matter: it may also wait on another blocker.
            todo.extend(edges[k])
        if found:
            held_by[n.key] = found

    def remaining(k: str) -> int:
        node = by_key[k]
        return max(0, node.total - node.done)

    blockers = []
    for b in blocked:
        held = sorted((k for k, bs in held_by.items() if b in bs), key=order.__getitem__)
        blockers.append(
            Blocker(
                key=b,
                held=held,
                held_items=sum(remaining(k) for k in held),
                own_items=remaining(b),
            )
        )
    blockers.sort(key=lambda b: (-b.held_items, -len(b.held), -b.own_items, order[b.key]))

    def breakdown(keys: Iterable[str]) -> Breakdown:
        ks = list(keys)
        total = sum(by_key[k].total for k in ks)
        done = sum(by_key[k].done for k in ks)
        blk = sum(remaining(k) for k in ks if k in blocked)
        held = sum(remaining(k) for k in ks if k in held_by)
        return Breakdown(total, done, blk, held, max(0, total - done - blk - held))

    return Result(
        blocked=blocked,
        held_by={k: sorted(v, key=order.__getitem__) for k, v in held_by.items()},
        blockers=blockers,
        total=breakdown(by_key),
        by_milestone={code: breakdown(keys) for code, keys in parts_of.items()},
    )


def shares(values: list[int], total: int) -> list[int]:
    """Whole percents that add up to 100 (largest remainder); a non-zero value shows at least 1."""
    if total <= 0:
        return [0 for _ in values]
    raw = [v * 100 / total for v in values]
    out = [int(r) for r in raw]
    for i, v in enumerate(values):
        if v > 0 and out[i] == 0:
            out[i] = 1
    left = 100 - sum(out)
    by_rest = sorted(range(len(values)), key=lambda i: raw[i] - int(raw[i]), reverse=True)
    i = 0
    while left > 0 and by_rest:
        idx = by_rest[i % len(by_rest)]
        if values[idx] > 0:
            out[idx] += 1
            left -= 1
        i += 1
    while left < 0:
        idx = max(range(len(out)), key=lambda j: out[j])
        out[idx] -= 1
        left += 1
    return out
