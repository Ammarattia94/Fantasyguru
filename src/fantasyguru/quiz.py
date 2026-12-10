"""Quiz questions about past FPL seasons, for the quiz Reel.

Every number comes from the official FPL API (`element-summary/{id}/` -> `history_past`), which only holds
players who are still in the game. So a question never claims "the most of all players": it asks about one
named player, or compares the three players it shows.
"""
from __future__ import annotations

import logging
import random

from .data import POS, get

log = logging.getLogger("fantasyguru")
TYPES = ("most_points", "points", "best_season", "most_goals", "price", "goals")
LETTERS = "ABC"


def _past(el: dict, cache: dict) -> list[dict]:
    if el["id"] not in cache:
        try:
            cache[el["id"]] = [s for s in get(f"element-summary/{el['id']}/")["history_past"] if s["minutes"] >= 1500]
        except Exception as exc:        # one player's history failing must not stop the quiz
            log.warning("quiz: no history for %s: %s", el["web_name"], exc)
            cache[el["id"]] = []
    return cache[el["id"]]


def _pool(fpl) -> list[dict]:
    """Well-known players: the most owned and the highest scorers, who are still available."""
    live = [e for e in fpl.elements if e["status"] != "u" and e["minutes"] > 0]
    owned = sorted(live, key=lambda e: -float(e["selected_by_percent"]))[:30]
    scorers = sorted(live, key=lambda e: -e["total_points"])[:30]
    return list({e["id"]: e for e in owned + scorers}.values())


def _numbers(rng: random.Random, right: int, lo: int, hi: int, floor: int = 0) -> list[int]:
    """The right number and two wrong ones that are clearly different from it and from each other."""
    for _ in range(50):
        a, b = right + rng.choice((-1, 1)) * rng.randint(lo, hi), right + rng.choice((-1, 1)) * rng.randint(lo, hi)
        if min(a, b) >= floor and abs(a - b) >= lo and a != right != b:
            out = [right, a, b]
            rng.shuffle(out)
            return out
    return []


def _three(rng: random.Random, fpl, pool: list[dict], cache: dict, stat: str, gap: int, close: int, positions=(1, 2, 3, 4)):
    """Three players who all played one past season, with one clear winner for `stat`."""
    players = [e for e in pool if e["element_type"] in positions]
    for _ in range(40):
        trio = rng.sample(players, 3)
        seasons = [{s["season_name"]: s for s in _past(e, cache)} for e in trio]
        shared = sorted(set(seasons[0]) & set(seasons[1]) & set(seasons[2]))
        rng.shuffle(shared)
        for name in shared:
            vals = sorted((s[name][stat] for s in seasons), reverse=True)
            if gap <= vals[0] - vals[1] <= close and vals[2] >= vals[0] * 0.45:
                return name, [(e, s[name][stat]) for e, s in zip(trio, seasons)]
    return None


def _one(rng: random.Random, pool: list[dict], cache: dict, need: int = 1, positions=(1, 2, 3, 4)):
    players = [e for e in pool if e["element_type"] in positions]
    rng.shuffle(players)
    for e in players[:10]:
        past = _past(e, cache)
        if len(past) >= need:
            return e, past
    return None


def make(fpl, img, seed: str, seen: list[str], order: tuple[str, ...] = TYPES) -> dict | None:
    """One question as a dict for the Reel, or None. `seen` holds the ids of questions already asked."""
    rng = random.Random(seed)
    pool, cache = _pool(fpl), {}
    start = rng.randrange(len(order))
    for kind in order[start:] + order[:start]:
        for _ in range(4):
            q = _build(kind, rng, fpl, img, pool, cache)
            if q and q["id"] not in seen:
                for letter, o in zip(LETTERS, q["options"]):
                    o["letter"] = letter
                q["answer"] = next(o["letter"] for o in q["options"] if o["correct"])
                return q
    return None


def _player_opt(fpl, img, e: dict, value: str, correct: bool) -> dict:
    return {"label": e["web_name"], "sub": f"{fpl.short(e['team'])} · {POS[e['element_type']]}", "photo": img.photo(e) or img.badge(e["team"]),
            "value": value, "correct": correct}


def _build(kind: str, rng, fpl, img, pool, cache) -> dict | None:
    if kind in ("most_points", "most_goals"):
        stat, unit, gap, close, pos = (("total_points", "pts", 4, 45, (1, 2, 3, 4)) if kind == "most_points" else ("goals_scored", "goals", 2, 8, (3, 4)))
        found = _three(rng, fpl, pool, cache, stat, gap, close, pos)
        if not found:
            return None
        season, trio = found
        best = max(v for _, v in trio)
        win = next(e for e, v in trio if v == best)
        what = "the most FPL points" if kind == "most_points" else "the most goals"
        return {"id": f"{kind}:{season}:" + "-".join(str(e["id"]) for e, _ in sorted(trio, key=lambda x: x[0]["id"])),
                "kicker": f"Season {season}", "question": f"Who scored {what} in {season}?", "hero": "", "hero_name": "",
                "options": [_player_opt(fpl, img, e, f"{v} {unit}", v == best) for e, v in trio],
                "fact": f"{win['web_name']}: {best} {unit} in {season}"}
    if kind in ("points", "goals", "price"):
        found = _one(rng, pool, cache, positions=(3, 4) if kind == "goals" else (1, 2, 3, 4))
        if not found:
            return None
        e, past = found
        s = rng.choice(past)
        season = s["season_name"]
        if kind == "points":
            right = s["total_points"]
            nums = _numbers(rng, right, 12, max(16, right // 5), floor=30)
            fmt, question, fact = (lambda n: f"{n} pts"), f"How many FPL points did {e['web_name']} score in {season}?", f"{e['web_name']}: {right} points in {season}"
        elif kind == "goals":
            right = s["goals_scored"]
            if right < 8:
                return None
            nums = _numbers(rng, right, 2, 5, floor=3)
            fmt, question, fact = (lambda n: f"{n} goals"), f"How many league goals did {e['web_name']} score in {season}?", f"{e['web_name']}: {right} goals in {season}"
        else:
            right = s["start_cost"]
            nums = [n for n in _numbers(rng, right // 5, 1, 3, floor=8)] if right % 5 == 0 and right >= 60 else []
            nums = [n * 5 for n in nums]
            if len(nums) != 3:
                return None
            fmt, question, fact = (lambda n: f"£{n / 10:.1f}m"), f"What did {e['web_name']} cost at the start of {season}?", f"{e['web_name']}: £{right / 10:.1f}m at the start of {season}"
        if not nums:
            return None
        return {"id": f"{kind}:{season}:{e['id']}", "kicker": f"Season {season}", "question": question,
                "hero": img.photo(e) or img.badge(e["team"]), "hero_name": e["web_name"],
                "options": [{"label": fmt(n), "sub": "", "photo": "", "value": "", "correct": n == right} for n in nums], "fact": fact}
    if kind == "best_season":
        found = _one(rng, pool, cache, need=3)
        if not found:
            return None
        e, past = found
        ranked = sorted(past, key=lambda s: -s["total_points"])
        if ranked[0]["total_points"] - ranked[1]["total_points"] < 4:
            return None
        picks = [ranked[0]] + rng.sample(ranked[1:], 2)
        picks.sort(key=lambda s: s["season_name"])
        best = ranked[0]
        return {"id": f"best_season:{e['id']}:" + "-".join(s["season_name"] for s in picks), "kicker": "Old seasons",
                "question": f"Which of these was {e['web_name']}'s best FPL season?", "hero": img.photo(e) or img.badge(e["team"]), "hero_name": e["web_name"],
                "options": [{"label": s["season_name"], "sub": "", "photo": "", "value": f"{s['total_points']} pts", "correct": s is best} for s in picks],
                "fact": f"{e['web_name']}: {best['total_points']} points in {best['season_name']}"}
    return None
