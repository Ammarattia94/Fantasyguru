"""What is due now. Light: only needs the FPL bootstrap and fixtures (no rendering).

Each due item is (kind, key, args). Keys are remembered in state["done"] once posted or skipped,
so every post goes out once. Order = priority: a run builds only the first item that is due.
"""
from __future__ import annotations

from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

from .data import FPL, parse_time

ORDER = ["roundup", "deadline", "captain", "injuries", "press", "price_changes", "fixtures", "dgw_alert", "history", "suspension",
         "gk_picks", "def_picks", "mid_picks", "fwd_picks", "clean_sheets", "scout_xi", "price_week",
         "review", "team_of_week", "flops", "club_points", "buy_sell", "quiz", "due_a_haul",
         "stat_of_day", "player_of_day", "versus", "hot", "budget", "differential", "set_pieces", "template_xi", "bonus_magnets", "fixture_runs",
         "price_watch"]
URGENT = {"roundup", "deadline", "captain"}     # these ignore the gap between posts and the quiet hours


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
        # more gameweek posts: schedule.before_deadline = {kind: hours before the deadline}
        for kind, hours in (sch.get("before_deadline") or {}).items():
            if timedelta(0) < to_deadline <= timedelta(hours=float(hours)):
                add(kind, f"{kind}:{gw}")

    if after("injuries") and _new_flags(state, fpl, now):
        add("injuries", f"injuries:{today}")
    if after("price_changes"):
        add("price_changes", f"price_changes:{today}")
    if after("buy_sell"):
        add("buy_sell", f"buy_sell:{today}")
    if after("price_watch"):
        add("price_watch", f"price_watch:{today}")
    # more daily posts: schedule.daily = {kind: "HH:MM"}; once a week: schedule.weekly = {kind: "Mon HH:MM"}
    for kind, at in (sch.get("daily") or {}).items():
        if local.time() >= _hhmm(at):
            add(kind, f"{kind}:{today}")
    for kind, spec in (sch.get("weekly") or {}).items():
        day, at = spec.split()
        if local.strftime("%a") == day and local.time() >= _hhmm(at):
            add(kind, f"{kind}:{today}")

    # after a gameweek: once FPL has finished checking its data, and only for a recent gameweek
    last = fpl.last_finished
    if last and last.get("data_checked") and parse_time(last["deadline_time"]) >= now - timedelta(days=10):
        gw = last["id"]
        for kind in ("review", "team_of_week", "due_a_haul"):
            if after(kind):
                add(kind, f"{kind}:{gw}", gw=gw)
        for kind, at in (sch.get("after_gameweek") or {}).items():
            if local.time() >= _hhmm(at):
                add(kind, f"{kind}:{gw}", gw=gw)

    items.sort(key=lambda it: ORDER.index(it[0]) if it[0] in ORDER else len(ORDER))
    # spread the posts out: nothing but the urgent ones during the quiet hours or too soon after the last post
    quiet = sch.get("quiet_hours")
    if quiet and _in_window(local.time(), _hhmm(quiet[0]), _hhmm(quiet[1])):
        return [it for it in items if it[0] in URGENT]
    limit = int(sch.get("max_posts_per_day", 0) or 0)
    match_day = any(f.get("kickoff_time") and parse_time(f["kickoff_time"]).astimezone(tz).date() == local.date() for f in fpl.fixtures)
    if match_day and sch.get("max_posts_match_day"):
        limit = int(sch["max_posts_match_day"])                # more room on days with Premier League matches
    sent_today = sum(1 for p in state.get("posts") or [] if p.get("at") and parse_time(p["at"]).astimezone(tz).date() == local.date())
    if limit and sent_today >= limit:
        return [it for it in items if it[0] in URGENT]
    gap = float(sch.get("min_gap_minutes", 0) or 0)
    last = max((p.get("at", "") for p in state.get("posts") or []), default="")
    if gap and last and now - parse_time(last) < timedelta(minutes=gap):
        return [it for it in items if it[0] in URGENT]
    return items


def _in_window(t: time, start: time, end: time) -> bool:
    """Is t inside start..end (the window may cross midnight)?"""
    return start <= t < end if start <= end else (t >= start or t < end)


def _new_flags(state: dict, fpl: FPL, now: datetime) -> bool:
    seen = parse_time(state.get("injuries_seen") or "") or (now - timedelta(hours=24))
    return any(e["status"] in ("i", "d", "s") and e.get("news_added") and parse_time(e["news_added"]) > seen
               for e in fpl.elements)
