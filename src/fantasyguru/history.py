"""Past meetings: what a player did the last times his club met the next opponent.

The official FPL data has no past seasons per opponent, so this reads ESPN's public match pages:
the last meetings of the two clubs (all competitions) and each match-day squad with goals and assists.
Nothing is guessed: a player we cannot match by name with certainty is treated as "no data".
"""
from __future__ import annotations

import logging
import time
import unicodedata
from datetime import datetime, timedelta

import httpx

from . import teamnames

log = logging.getLogger("fantasyguru")
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer/eng.1"
_cache: dict = {}


def _get(path: str, **params) -> dict:
    key = (path, tuple(sorted(params.items())))
    if key not in _cache:
        for attempt in range(3):
            try:
                r = httpx.get(f"{ESPN}/{path}", params=params, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
                r.raise_for_status()
                _cache[key] = r.json()
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(2)
    return _cache[key]


def _n(text: str) -> str:
    """Lower case, no accents or punctuation."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))
    return " ".join(text.lower().replace("-", " ").replace(".", " ").replace("'", "").split())


def find_event(home: str, away: str, kickoff: datetime) -> str | None:
    """ESPN's id of the match between these two clubs around this kickoff."""
    for day in (kickoff, kickoff - timedelta(days=1), kickoff + timedelta(days=1)):
        for e in _get("scoreboard", dates=day.strftime("%Y%m%d")).get("events", []):
            sides = {c.get("homeAway"): c["team"].get("displayName", "") for c in e["competitions"][0]["competitors"]}
            if teamnames.score(home, sides.get("home", "")) >= 80 and teamnames.score(away, sides.get("away", "")) >= 80:
                return e["id"]
    return None


def meetings(event_id: str, limit: int = 5) -> list[dict]:
    """The clubs' last finished meetings, newest first: id, date, home/away names and scores."""
    out = []
    for series in _get("summary", event=event_id).get("seasonseries") or []:
        for e in series.get("events") or []:
            if e.get("status") != "post":
                continue
            sides = {c.get("homeAway"): c for c in e.get("competitors") or []}
            if "home" not in sides or "away" not in sides:
                continue
            try:
                out.append({"id": e["id"], "date": datetime.fromisoformat(e["date"].replace("Z", "+00:00")),
                            "home": sides["home"]["team"].get("displayName") or sides["home"]["team"].get("abbreviation", ""),
                            "away": sides["away"]["team"].get("displayName") or sides["away"]["team"].get("abbreviation", ""),
                            "hs": int(sides["home"]["score"]), "as": int(sides["away"]["score"])})
            except (KeyError, TypeError, ValueError):
                continue
    seen, uniq = set(), []
    for g in sorted(out, key=lambda g: g["date"], reverse=True):
        if g["id"] not in seen:
            seen.add(g["id"])
            uniq.append(g)
    return uniq[:limit]


def _same(el: dict, athlete: dict) -> bool:
    full, web, disp = _n(f"{el['first_name']} {el['second_name']}"), _n(el["web_name"]), _n(athlete.get("displayName", ""))
    if not disp:
        return False
    if disp in (full, web):
        return True
    ft, dt = full.split(), disp.split()
    if len(dt) >= 2 and set(dt) <= set(ft):
        return True
    return len(dt) >= 2 and dt[-1] == ft[-1] and dt[0][0] == ft[0][0]


def player_line(event_id: str, club: str, el: dict) -> dict | None:
    """His line in one past match for this club: played, goals, assists.
    None when there is no squad data for the match or the name match is not certain."""
    for r in _get("summary", event=event_id).get("rosters") or []:
        if teamnames.score(club, (r.get("team") or {}).get("displayName", "")) < 80:
            continue
        squad = r.get("roster") or []
        if not squad:
            return None
        found = [p for p in squad if _same(el, p.get("athlete") or {})]
        if len(found) > 1:
            return None
        if not found:
            return {"played": False, "goals": 0, "assists": 0}
        p = found[0]
        st = {x.get("abbreviation"): x.get("displayValue") for x in p.get("stats") or []}
        num = lambda k: int(float(st.get(k) or 0))  # noqa: E731
        return {"played": num("APP") > 0 or bool(p.get("starter")) or bool(p.get("subbedIn")), "goals": num("G"), "assists": num("A")}
    return None
