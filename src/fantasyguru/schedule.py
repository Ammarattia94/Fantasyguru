"""What is due now. Light: only needs the FPL bootstrap and fixtures (no rendering).

Each due item is (kind, key, args). Keys are remembered in state["done"] once posted or skipped,
so every post goes out once. Order = priority: a run builds only the first item that is due.
"""
from __future__ import annotations

from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

from .data import FPL, parse_time

ORDER = ["roundup", "captain", "injuries", "price_changes", "fixtures", "suspension",
         "review", "team_of_week", "buy_sell", "due_a_haul", "price_watch"]


def _hhmm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def due(cfg: dict, state: dict, fpl: FPL, now: datetime | None = None) -> list[tuple[str, str, dict]]:
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(cfg["display"]["timezone"])
    local = now.astimezone(tz)
    today = local.date().isoformat()
    sch = cfg["schedule"]
    done = state.get("done", {})
    after = lambda key: local.time() >= _hhmm(sch[key])  # noqa: E731
    items: list[tuple[str, str, dict]] = []

    def add(kind: str, key: str, **args) -> None:
        if key not in done:
            items.append((kind, key, args))

    # kickoff-slot round-ups: every match in the slot has finished (provisionally)
    max_age = timedelta(hours=float(sch.get("roundup_max_age_hours", 12)))
    slots: dict[str, list[dict]] = {}
    for f in fpl.fixtures:
        if f.get("kickoff_time"):
            slots.setdefault(f["kickoff_time"], []).append(f)
    for ko, games in sorted(slots.items()):
        start = parse_time(ko)
        if now - max_age <= start <= now and all(g.get("finished_provisional") or g.get("finished") for g in games):
            add("roundup", f"roundup:{ko}", kickoff=ko)

    nxt = fpl.next_event
    if nxt and nxt.get("deadline_time"):
        to_deadline = parse_time(nxt["deadline_time"]) - now
        gw = nxt["id"]
        if timedelta(0) < to_deadline <= timedelta(hours=float(sch["captain_hours_before"])):
            add("captain", f"captain:{gw}")
        if timedelta(0) < to_deadline <= timedelta(hours=float(sch["fixtures_hours_before"])) and after("fixtures_after"):
            add("fixtures", f"fixtures:{gw}")
        if timedelta(0) < to_deadline <= timedelta(hours=float(sch["suspension_hours_before"])) and after("suspension_after"):
            add("suspension", f"suspension:{gw}")

    if after("injuries") and _new_flags(state, fpl, now):
        add("injuries", f"injuries:{today}")
    if after("price_changes"):
        add("price_changes", f"price_changes:{today}")
    if after("buy_sell"):
        add("buy_sell", f"buy_sell:{today}")
    if after("price_watch"):
        add("price_watch", f"price_watch:{today}")

    # after a gameweek: once FPL has finished checking its data, and only for a recent gameweek
    last = fpl.last_finished
    if last and last.get("data_checked") and parse_time(last["deadline_time"]) >= now - timedelta(days=10):
        gw = last["id"]
        for kind in ("review", "team_of_week", "due_a_haul"):
            if after(kind):
                add(kind, f"{kind}:{gw}", gw=gw)

    items.sort(key=lambda it: ORDER.index(it[0]))
    return items


def _new_flags(state: dict, fpl: FPL, now: datetime) -> bool:
    seen = parse_time(state.get("injuries_seen") or "") or (now - timedelta(hours=24))
    return any(e["status"] in ("i", "d", "s") and e.get("news_added") and parse_time(e["news_added"]) > seen
               for e in fpl.elements)
