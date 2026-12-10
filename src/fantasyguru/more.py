"""More post types, added onto the Builder.

They share three designs: a ranked list (list.html.j2) followed by one big-photo slide per player
(player.html.j2), a two-player duel (versus.html.j2) and the pitch XI (dreamteam.html.j2).
Everything comes from official FPL data; "history" also reads past meetings from ESPN (history.py).
Nothing here is written by an AI: every line is a number or a fixed phrase.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import timedelta

from . import history as past
from . import posts as P
from . import teamnames
from .data import parse_time
from .render import html

POS = P.POS
log = logging.getLogger("fantasyguru")
Post, Skip = P.Post, P.Skip

TITLES = {
    "press": lambda c: "Press <em>room</em>",
    "hot": lambda c: 'On <em class="down">fire</em>',
    "differential": lambda c: "Secret <em>weapons</em>",
    "budget": lambda c: "Budget <em>heroes</em>",
    "bonus_magnets": lambda c: "Bonus <em>magnets</em>",
    "set_pieces": lambda c: "Spot-kick <em>kings</em>",
    "gk_picks": lambda c: "The <em>wall</em>",
    "def_picks": lambda c: "Iron <em>defence</em>",
    "mid_picks": lambda c: "Engine <em>room</em>",
    "fwd_picks": lambda c: "Strike <em>force</em>",
    "flops": lambda c: f'GW{c["gw"]} <em class="down">flops</em>',
    "club_points": lambda c: "Club <em>power</em>",
    "price_week": lambda c: "Week's <em>movers</em>",
    "fixture_runs": lambda c: "Road <em>ahead</em>",
    "clean_sheets": lambda c: "Clean sheet <em>watch</em>",
    "dgw_alert": lambda c: 'Fixture <em class="down">alert</em>',
    "deadline": lambda c: 'Final <em class="down">call</em>',
    "versus": lambda c: "Pick <em>one</em>",
    "template_xi": lambda c: "The <em>template</em>",
    "scout_xi": lambda c: "Scout <em>XI</em>",
    "history": lambda c: 'Old <em class="down">enemies</em>',
    "player_of_day": lambda c: "", "stat_of_day": lambda c: "", "quiz": lambda c: "",
}
TEMPLATE = {**{k: "list.html.j2" for k in TITLES}, "price_week": "price_changes.html.j2", "versus": "versus.html.j2",
            "template_xi": "dreamteam.html.j2", "scout_xi": "dreamteam.html.j2",
            "player_of_day": "player.html.j2", "stat_of_day": "player.html.j2", "quiz": "reel_quiz.html.j2"}
AFTER_GW = ("flops", "club_points")     # these take the finished gameweek as an argument


def _f(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _num(value) -> str:
    """9.82 stays 9.82, 12.0 becomes 12."""
    f = _f(value)
    return str(int(f)) if f == int(f) else f"{f:g}"


# ---- helpers (become Builder methods) ---------------------------------------------------------
def usable(b) -> list[dict]:
    """Fit players who have actually played."""
    need = int(b.cfg.get("fpl", {}).get("min_minutes", 270))
    return [e for e in b.fpl.elements if e["status"] == "a" and e["minutes"] >= need]


def opponents(b) -> dict[int, str]:
    """team id -> "vs CHE (H)" for the next gameweek."""
    nxt = b.fpl.next_event
    out = defaultdict(list)
    for f in (b.fpl.gw_fixtures(nxt["id"]) if nxt else []):
        out[f["team_h"]].append(f"{b.fpl.short(f['team_a'])} (H)")
        out[f["team_a"]].append(f"{b.fpl.short(f['team_h'])} (A)")
    return {t: "vs " + " + ".join(v) for t, v in out.items()}


def gw_meta(b) -> str:
    nxt = b.fpl.next_event
    return f"GW{nxt['id']}" if nxt else "Fantasy Guru"


def prow(b, e: dict, num, label: str, note: str = "", tone: str = "", chips: bool = True) -> dict:
    """A list row for a player."""
    return {"name": e["web_name"], "small": f"{b.fpl.short(e['team'])} · {POS[e['element_type']]} · £{b.price(e)}m", "note": note,
            "num": num, "label": label, "tone": tone, "photo": b.img.photo(e), "crest": b.img.badge(e["team"]),
            "chips": b.next_fx(e["team"]) if chips else [], "el": e}


def card(b, r: dict, kicker: str, boxes: list[tuple], why: str, rank: str = "", tone: str = "", games: list | None = None) -> dict:
    """A big-photo slide for a list row."""
    e = r["el"]
    return {"kicker": kicker, "tone": tone, "name": e["web_name"], "rank": rank,
            "line": f"{b.fpl.short(e['team'])} · {POS[e['element_type']]} · £{b.price(e)}m · {b.own(e)}% owned",
            "photo": r["photo"], "crest": r["crest"], "fx": [] if games else b.next_fx(e["team"]), "games": games or [],
            "boxes": [{"num": n, "label": l} for n, l in boxes], "why": why}


def single(b, meta: str, c: dict) -> str:
    """One player slide as a whole post (no "2/5" counter)."""
    ctx = {"brand": b.brand, "meta": meta, **c}
    if b.base != "_base.html.j2":
        ctx["base"] = b.base
    return html("player.html.j2", **ctx)


def listing(b, kind: str, key: str, *, meta: str, sub: str, rows: list[dict], title: str, summary: str, caption: list[str],
            cards: list[dict] | None = None, ranked: bool = True, pics: bool = True, **ctx) -> Post:
    pages = [b.page(kind, meta=meta, sub=sub, rows=rows, title=title, ranked=ranked, pics=pics, **ctx)]
    if cards:
        pages += b.slides(meta, cards)
    return Post(kind, key, pages, b.caption(*caption), summary)


def day_pick(b, items: list):
    """A different item each day, the same one all day."""
    return items[b.local(b.now).toordinal() % len(items)]


# ---- ranked player lists ----------------------------------------------------------------------
def hot(b, key: str):
    pool = sorted(usable(b), key=lambda e: -_f(e["form"]))[:5]
    if len(pool) < 3:
        return Skip("hot", key, "not enough players")
    rows = [prow(b, e, e["form"], "form", f"{e['total_points']} points this season · {b.own(e)}% owned") for e in pool]
    cards = [card(b, r, "On fire", [(r["el"]["form"], "form: points a game, last 30 days"), (r["el"]["points_per_game"], "season average"),
                                   (b.own(r["el"]) + "%", "of managers own him")],
                  f"{r['el']['goals_scored']} goals and {r['el']['assists']} assists this season.", rank=f"#{i}") for i, r in enumerate(rows, 1)]
    return listing(b, "hot", key, meta=gw_meta(b), sub="Best form in the game right now · swipe for each player ➜", rows=rows, cards=cards,
                   title="On <em>fire</em>", summary=f"On fire: {pool[0]['web_name']}",
                   caption=["🔥 On fire: the best form in FPL right now", "",
                            *[f"{i}. {e['web_name']} ({b.fpl.short(e['team'])}) — form {e['form']}" for i, e in enumerate(pool, 1)], "", "Who are you bringing in? 👇"])


def differential(b, key: str):
    opp = opponents(b)
    pool = [e for e in usable(b) if _f(e["selected_by_percent"]) < 5 and e["team"] in opp]
    pool = sorted(pool, key=lambda e: -(_f(e["ep_next"]) + _f(e["form"])))[:5]
    if len(pool) < 3:
        return Skip("differential", key, "not enough players")
    rows = [prow(b, e, b.own(e) + "%", "owned", f"{opp[e['team']]} · form {e['form']} · {e['ep_next']} expected points") for e in pool]
    cards = [card(b, r, "Secret weapon", [(b.own(r["el"]) + "%", "of managers own him"), (r["el"]["form"], "form"),
                                         (r["el"]["ep_next"], "expected points this gameweek")],
                  "Hardly anyone owns him. That is the point.", rank=f"#{i}") for i, r in enumerate(rows, 1)]
    return listing(b, "differential", key, meta=gw_meta(b), sub="Under 5% owned and in form · swipe for each player ➜", rows=rows, cards=cards,
                   title="Secret <em>weapons</em>", summary=f"Differentials: {pool[0]['web_name']}",
                   caption=["🕵️ Differentials: under 5% owned and in form", "",
                            *[f"{e['web_name']} ({b.fpl.short(e['team'])}, £{b.price(e)}m) — {b.own(e)}% owned, form {e['form']}" for e in pool], "",
                            "Brave enough? 👇"])


def budget(b, key: str):
    pool = sorted([e for e in usable(b) if e["now_cost"] <= 55], key=lambda e: -_f(e["form"]))[:5]
    if len(pool) < 3:
        return Skip("budget", key, "not enough players")
    rows = [prow(b, e, "£" + b.price(e), "million", f"Form {e['form']} · {e['total_points']} points this season · {b.own(e)}% owned") for e in pool]
    cards = [card(b, r, "Budget hero", [("£" + b.price(r["el"]) + "m", "price"), (r["el"]["form"], "form"), (str(r["el"]["total_points"]), "points this season")],
                  "Cheap, playing and scoring points.", rank=f"#{i}") for i, r in enumerate(rows, 1)]
    return listing(b, "budget", key, meta=gw_meta(b), sub="£5.5m or less, best form first · swipe for each player ➜", rows=rows, cards=cards,
                   title="Budget <em>heroes</em>", summary=f"Budget heroes: {pool[0]['web_name']}",
                   caption=["💸 Budget heroes: £5.5m or less", "",
                            *[f"{e['web_name']} ({b.fpl.short(e['team'])}, £{b.price(e)}m) — form {e['form']}" for e in pool], "", "Who frees up your budget? 👇"])


def bonus_magnets(b, key: str):
    pool = sorted(usable(b), key=lambda e: -e["bonus"])[:5]
    if len(pool) < 3 or not pool[0]["bonus"]:
        return Skip("bonus_magnets", key, "no bonus points yet")
    rows = [prow(b, e, str(e["bonus"]), "bonus points", f"{e['total_points']} points this season · {b.own(e)}% owned") for e in pool]
    cards = [card(b, r, "Bonus magnet", [(str(r["el"]["bonus"]), "bonus points this season"), (str(r["el"]["bps"]), "bonus-system score"),
                                        (str(r["el"]["total_points"]), "total points")],
                  "Bonus points are the difference in a tight week.", rank=f"#{i}") for i, r in enumerate(rows, 1)]
    return listing(b, "bonus_magnets", key, meta=gw_meta(b), sub="Most bonus points this season · swipe for each player ➜", rows=rows, cards=cards,
                   title="Bonus <em>magnets</em>", summary=f"Bonus magnets: {pool[0]['web_name']}",
                   caption=["🧲 Bonus magnets: most bonus points this season", "",
                            *[f"{i}. {e['web_name']} — {e['bonus']} bonus" for i, e in enumerate(pool, 1)], "", "How many do you own? 👇"])


def set_pieces(b, key: str):
    pool = b.by_ownership([e for e in b.fpl.elements if e.get("penalties_order") == 1 and e["status"] == "a"])[:6]
    if len(pool) < 3:
        return Skip("set_pieces", key, "no set-piece data")

    def duties(e):
        out = ["Penalties"]
        if e.get("direct_freekicks_order") == 1:
            out.append("free kicks")
        if e.get("corners_and_indirect_freekicks_order") == 1:
            out.append("corners")
        return " · ".join(out)
    rows = [prow(b, e, str(e["goals_scored"]), "goals", f"{duties(e)} · {b.own(e)}% owned", chips=False) for e in pool]
    cards = [card(b, r, "On penalties", [(str(r["el"]["goals_scored"]), "goals this season"), (_num(r["el"]["expected_goals"]), "expected goals"),
                                        (b.own(r["el"]) + "%", "of managers own him")],
                  f"First choice for his club: {duties(r['el']).lower()}.") for r in rows[:4]]
    return listing(b, "set_pieces", key, meta=gw_meta(b), sub="First-choice penalty takers, most-owned first · swipe ➜", rows=rows, cards=cards, ranked=False,
                   title="Spot-kick <em>kings</em>", summary=f"Penalty takers: {len(pool)} players",
                   caption=["🎯 Who is on penalties?", "", *[f"{e['web_name']} ({b.fpl.short(e['team'])}): {duties(e).lower()}" for e in pool], "",
                            "Source: official FPL set-piece notes. Save this one 📌"])


def _position(kind: str, et: int, plural: str, kicker: str):
    def build(b, key: str):
        opp = opponents(b)
        pool = sorted([e for e in b.fpl.elements if e["status"] == "a" and e["element_type"] == et and e["team"] in opp and e["minutes"] > 0],
                      key=lambda e: -_f(e["ep_next"]))[:5]
        if len(pool) < 3:
            return Skip(kind, key, "no gameweek ahead")
        rows = [prow(b, e, e["ep_next"], "expected pts", f"{opp[e['team']]} · form {e['form']} · {b.own(e)}% owned") for e in pool]
        cards = [card(b, r, kicker, [(r["el"]["ep_next"], "expected points this gameweek"), (r["el"]["form"], "form"), (b.own(r["el"]) + "%", "of managers own him")],
                      f"{opp[r['el']['team']].replace('vs', 'Plays')} this gameweek.", rank=f"#{i}") for i, r in enumerate(rows, 1)]
        return listing(b, kind, key, meta=gw_meta(b), sub=f"Best {plural} for this gameweek, by expected points · swipe ➜", rows=rows, cards=cards,
                       title=f"Best <em>{plural}</em>", summary=f"Best {plural}: {pool[0]['web_name']}",
                       caption=[f"🧤 {gw_meta(b)}: the best {plural} by expected points" if et == 1 else f"⭐ {gw_meta(b)}: the best {plural} by expected points", "",
                                *[f"{i}. {e['web_name']} ({b.fpl.short(e['team'])}) {opp[e['team']]} — {e['ep_next']} pts" for i, e in enumerate(pool, 1)], "",
                                "Who is in your team? 👇"])
    build.__name__ = kind
    return build


# ---- after a gameweek ---------------------------------------------------------------------------
def flops(b, key: str, gw: int):
    live = b.fpl.live(gw)
    pool = [e for e in b.by_ownership(b.fpl.elements)[:25] if e["id"] in live and live[e["id"]].get("total_points", 99) <= 2][:6]
    if len(pool) < 3:
        return Skip("flops", key, "the popular players delivered")
    rows = [prow(b, e, str(live[e["id"]]["total_points"]), "points", f"{b.own(e)}% of managers own him · played {live[e['id']].get('minutes', 0)} minutes",
                 tone="down", chips=False) for e in pool]
    cards = [card(b, r, f"GW{gw} flop", [(str(live[r["el"]["id"]]["total_points"]), f"points in GW{gw}"), (b.own(r["el"]) + "%", "of managers own him"),
                                         (r["el"]["form"], "form")],
                  "Keep the faith or move on?", tone="down") for r in rows[:4]]
    return listing(b, "flops", key, meta=f"After GW{gw}", sub="Popular players who let their owners down · swipe ➜", rows=rows, cards=cards, ranked=False, gw=gw,
                   title=f"GW{gw} <em>flops</em>", summary=f"GW{gw} flops: {pool[0]['web_name']}",
                   caption=[f"😬 GW{gw} flops: popular players who blanked", "",
                            *[f"{e['web_name']} — {live[e['id']]['total_points']} pts ({b.own(e)}% owned)" for e in pool], "", "Who hurt you most? 👇"])


def club_points(b, key: str, gw: int):
    live, E, T = b.fpl.live(gw), b.fpl.E, b.fpl.T
    total, best = defaultdict(int), {}
    for pid, s in live.items():
        if pid not in E:
            continue
        team, pts = E[pid]["team"], s.get("total_points", 0)
        total[team] += pts
        if team not in best or pts > best[team][1]:
            best[team] = (E[pid]["web_name"], pts)
    top = sorted(total, key=lambda t: -total[t])[:6]
    if len(top) < 3 or not total[top[0]]:
        return Skip("club_points", key, "no points data")
    rows = [{"name": T[t]["name"], "small": "", "note": f"Top scorer: {best[t][0]} ({best[t][1]} pts)", "num": str(total[t]), "label": "FPL points",
             "tone": "", "photo": "", "crest": b.img.badge(t), "chips": b.next_fx(t)} for t in top]
    return listing(b, "club_points", key, meta=f"After GW{gw}", sub=f"Which clubs gave managers the most points in GW{gw}", rows=rows, gw=gw,
                   title="Club <em>power</em>", summary=f"GW{gw} club points: {T[top[0]]['name']}",
                   caption=[f"🏟️ GW{gw}: FPL points by club", "", *[f"{i}. {T[t]['name']} — {total[t]} pts (top: {best[t][0]})" for i, t in enumerate(top, 1)], "",
                            "Time to double up? 👇"])


# ---- reels ----------------------------------------------------------------------------------------
def quiz(b, key: str):
    """A quiz Reel about a past FPL season: a question, three options, a countdown, then the answer."""
    from . import quiz as Q, video
    from .render import html
    seen = list(b.state.get("quiz_seen") or [])
    q = Q.make(b.fpl, b.img, key, seen)
    if not q:
        return Skip("quiz", key, "no good quiz question could be built today")
    tl = video.quiz_timeline()
    look = day_pick(b, ["popart", "manga"])                  # the quiz has its own two looks, one day each
    page = html("reel_quiz.html.j2", q=q, timeline=tl, handle=b.brand["handle"], look=look)
    cap = b.caption(f"🧠 FPL quiz: {q['question']}", "", *[f"{o['letter']}) {o['label']}" for o in q["options"]], "",
                    "Comment A, B or C before the buzzer, then watch for the answer. ⏱️", "Follow for a new quiz every day.")
    return Post("quiz", key, [page], cap, f"Quiz Reel: {q['question']}", {"quiz_seen": (seen + [q["id"]])[-120:]}, reel={"timeline": tl, "look": look})


# ---- clubs and fixtures -------------------------------------------------------------------------
def fixture_runs(b, key: str):
    T = b.fpl.T
    runs = []
    for t in T:
        fx = b.next_fx(t, 5)
        if len(fx) >= 3:
            runs.append((sum(f["d"] for f in fx) / len(fx), t, fx))
    runs.sort(key=lambda r: r[0])
    if len(runs) < 6:
        return Skip("fixture_runs", key, "no fixtures ahead")
    picks = [(r, "up") for r in runs[:3]] + [(r, "down") for r in runs[-3:]]
    rows = [{"name": T[t]["name"], "small": "easy run" if tone == "up" else "hard run", "note": "", "num": f"{avg:.1f}", "label": "average difficulty",
             "tone": tone, "photo": "", "crest": b.img.badge(t), "chips": fx} for (avg, t, fx), tone in picks]
    return listing(b, "fixture_runs", key, meta=gw_meta(b), sub="Next five matches: the three kindest and the three hardest runs", rows=rows, ranked=False,
                   title="Road <em>ahead</em>", summary=f"Fixture runs: {T[runs[0][1]]['name']} easiest",
                   caption=["🛣️ Fixture runs: the next five matches", "",
                            "✅ Kindest: " + ", ".join(T[t]["name"] for _, t, _ in runs[:3]),
                            "⛔ Hardest: " + ", ".join(T[t]["name"] for _, t, _ in runs[-3:]), "", "Plan your transfers around it 👇"])


def clean_sheets(b, key: str):
    nxt = b.fpl.next_event
    if not nxt:
        return Skip("clean_sheets", key, "season over")
    T, opp = b.fpl.T, opponents(b)
    diff = {}
    for f in b.fpl.gw_fixtures(nxt["id"]):
        diff.setdefault(f["team_h"], f["team_h_difficulty"])
        diff.setdefault(f["team_a"], f["team_a_difficulty"])
    out = []
    for t in T:
        keepers = [e for e in b.fpl.elements if e["team"] == t and e["element_type"] == 1 and e["minutes"] > 0]
        if not keepers or t not in diff:
            continue
        k = max(keepers, key=lambda e: e["minutes"])
        xgc = _f(k.get("expected_goals_conceded_per_90"))
        # a defence only counts when it really is tight (expected goals against) and the match is not a hard one
        if 0 < xgc <= 1.4 and diff[t] <= 3 and k["clean_sheets"] >= 2:
            out.append((xgc * diff[t], t, k, xgc))
    out.sort(key=lambda r: r[0])
    top = out[:5]
    if len(top) < 3:
        return Skip("clean_sheets", key, "no tight defence with a kind match")
    rows = [{"name": T[t]["name"], "small": f"{opp.get(t, '')} · {k['web_name']} in goal", "note": f"Concedes {xgc:.1f} expected goals a game",
             "num": str(k["clean_sheets"]), "label": "clean sheets", "tone": "", "photo": "", "crest": b.img.badge(t), "chips": b.next_fx(t)} for _, t, k, xgc in top]
    return listing(b, "clean_sheets", key, meta=gw_meta(b), sub="Tight defences with a kind match this gameweek", rows=rows,
                   title="Clean sheet <em>watch</em>", summary=f"Clean sheet watch: {T[top[0][1]]['name']}",
                   caption=[f"🧱 {gw_meta(b)} clean sheet watch", "", *[f"{i}. {T[t]['name']} {opp.get(t, '')}" for i, (_, t, _, _) in enumerate(top, 1)], "",
                            "Which defence are you backing? 👇"])


def dgw_alert(b, key: str):
    nxt = b.fpl.next_event
    if not nxt:
        return Skip("dgw_alert", key, "season over")
    T, rows, lines = b.fpl.T, [], []
    for gw in range(nxt["id"], nxt["id"] + 4):
        games = [f for f in b.fpl.fixtures if f.get("event") == gw]
        if not games:
            continue
        count = defaultdict(list)
        for f in games:
            count[f["team_h"]].append(b.fpl.short(f["team_a"]) + " (H)")
            count[f["team_a"]].append(b.fpl.short(f["team_h"]) + " (A)")
        for t in T:
            if len(count[t]) >= 2:
                rows.append({"name": T[t]["name"], "small": f"GW{gw}", "note": "Plays twice: " + " + ".join(count[t]), "tone": "up", "photo": "", "crest": b.img.badge(t), "chips": []})
                lines.append(f"✅ GW{gw}: {T[t]['name']} play twice")
            elif not count[t]:
                rows.append({"name": T[t]["name"], "small": f"GW{gw}", "note": "No match this gameweek", "tone": "down", "photo": "", "crest": b.img.badge(t), "chips": []})
                lines.append(f"⛔ GW{gw}: {T[t]['name']} have no match")
    if not rows:
        return Skip("dgw_alert", key, "no double or blank gameweek")
    return listing(b, "dgw_alert", key, meta=gw_meta(b), sub="Doubles and blanks in the next four gameweeks", rows=rows[:6], ranked=False,
                   title="Fixture <em>alert</em>", summary=f"Fixture alert: {len(rows)} clubs",
                   caption=["🚨 Double and blank gameweeks ahead", "", *lines[:12], "", "Plan your chips 👇"])


def press(b, key: str):
    since = b.now - timedelta(hours=float(b.cfg.get("schedule", {}).get("press_hours", 36)))
    fresh = [e for e in b.fpl.elements if e.get("news") and e.get("news_added") and parse_time(e["news_added"]) >= since
             and _f(e["selected_by_percent"]) >= 0.3]
    if len(fresh) < 3:
        return Skip("press", key, "no fresh team news")
    T, by_team = b.fpl.T, defaultdict(list)
    for e in b.by_ownership(fresh):
        by_team[e["team"]].append(e)
    teams = sorted(by_team, key=lambda t: -sum(_f(e["selected_by_percent"]) for e in by_team[t]))

    def short(news: str) -> str:
        news = news.split(" - Expected")[0].strip()
        return news if len(news) <= 58 else news[:55].rstrip() + "…"
    rows = [{"name": T[t]["name"], "small": "", "note": "", "lines": [(e["web_name"] + ":", short(e["news"])) for e in by_team[t][:3]],
             "photo": "", "crest": b.img.badge(t), "chips": []} for t in teams]
    chunks = [rows[i:i + 5] for i in range(0, min(len(rows), 15), 5)]
    meta = gw_meta(b)
    pages = [b.page("press", meta=meta + (f" · {i}/{len(chunks)}" if len(chunks) > 1 else ""), sub="Latest official team news, club by club", rows=chunk,
                    title="Press <em>room</em>", ranked=False, pics=True) for i, chunk in enumerate(chunks, 1)]
    cap = b.caption("🎙️ Press room: the latest team news", "",
                    *[f"{T[t]['name']}: " + "; ".join(f"{e['web_name']} ({short(e['news'])})" for e in by_team[t][:3]) for t in teams[:10]], "",
                    "Source: official FPL team news. Check your team before the deadline 👇")
    return Post("press", key, pages, cap, f"Press room: {len(fresh)} updates")


def deadline(b, key: str):
    nxt = b.fpl.next_event
    if not nxt:
        return Skip("deadline", key, "season over")
    opp = opponents(b)
    fit = [e for e in b.fpl.elements if e["status"] == "a" and e["team"] in opp]
    if not fit:
        return Skip("deadline", key, "no fixtures")
    cap_el = max(fit, key=lambda e: _f(e["ep_next"]))
    bought = max(b.fpl.elements, key=lambda e: e.get("transfers_in_event") or 0)
    sold = max(b.fpl.elements, key=lambda e: e.get("transfers_out_event") or 0)
    doubts = b.by_ownership([e for e in b.fpl.elements if e["status"] == "d"])
    k = lambda n: f"{n / 1000:.0f}k"  # noqa: E731
    rows = [prow(b, cap_el, cap_el["ep_next"], "expected pts", f"Top captain pick · {opp[cap_el['team']]}", chips=False),
            prow(b, bought, k(bought["transfers_in_event"]), "bought", "Most bought this gameweek", tone="up", chips=False),
            prow(b, sold, k(sold["transfers_out_event"]), "sold", "Most sold this gameweek", tone="down", chips=False)]
    if doubts:
        d = doubts[0]
        chance = d.get("chance_of_playing_next_round")
        rows.append(prow(b, d, f"{chance}%" if chance is not None else "?", "chance to play", (d.get("news") or "Doubtful").split(" - Expected")[0][:60], tone="down", chips=False))
    when = b.local(nxt["deadline_time"])
    hours = max(1, round((parse_time(nxt["deadline_time"]) - b.now).total_seconds() / 3600))
    return listing(b, "deadline", key, meta=f"GW{nxt['id']} deadline", sub=f"Deadline {when.strftime('%a %H:%M')} · about {hours} hour{'s' * (hours != 1)} to go", rows=rows,
                   ranked=False, title="Final <em>call</em>", summary=f"GW{nxt['id']} deadline reminder",
                   caption=[f"⏰ GW{nxt['id']} deadline: {when.strftime('%a %H:%M')}", "", f"👑 Top captain pick: {cap_el['web_name']} {opp[cap_el['team']]}",
                            f"📈 Most bought: {bought['web_name']}", f"📉 Most sold: {sold['web_name']}",
                            *([f"🤕 Biggest doubt: {doubts[0]['web_name']}"] if doubts else []), "", "Team set? 👇"])


# ---- one player -----------------------------------------------------------------------------------
def player_of_day(b, key: str):
    pool = sorted(usable(b), key=lambda e: -_f(e["form"]))[:20]
    if not pool:
        return Skip("player_of_day", key, "no players")
    e = day_pick(b, pool)
    r = prow(b, e, "", "")
    c = card(b, r, "Player of the day", [(e["form"], "form: points a game, last 30 days"), (str(e["total_points"]), "points this season"), (b.own(e) + "%", "of managers own him")],
             f"{e['goals_scored']} goals, {e['assists']} assists and {e['bonus']} bonus points this season.")
    cap = b.caption(f"🌟 Player of the day: {e['web_name']} ({b.fpl.short(e['team'])}, £{b.price(e)}m)", "",
                    f"Form {e['form']} · {e['total_points']} points · {b.own(e)}% owned", "", "In your team? 👇")
    return Post("player_of_day", key, [single(b, gw_meta(b), c)], cap, f"Player of the day: {e['web_name']}")


STATS = [("expected_goals", "expected goals"), ("expected_assists", "expected assists"), ("goals_scored", "goals"), ("assists", "assists"),
         ("bonus", "bonus points"), ("saves", "saves"), ("clean_sheets", "clean sheets"), ("defensive_contribution", "defensive actions"),
         ("total_points", "FPL points"), ("bps", "bonus-system points"), ("recoveries", "ball recoveries"), ("tackles", "tackles"),
         ("threat", "threat rating"), ("creativity", "creativity rating")]


def stat_of_day(b, key: str):
    cats = [(f, l) for f, l in STATS if any(_f(e.get(f)) > 0 for e in b.fpl.elements)]
    if not cats:
        return Skip("stat_of_day", key, "no stats yet")
    field, label = day_pick(b, cats)
    top = sorted(b.fpl.elements, key=lambda e: -_f(e.get(field)))[:3]
    e, second, third = top
    lead = _f(e[field]) - _f(second[field])
    why = f"Nobody in the league has more {label}." if lead > 0 else f"Level with {second['web_name']} at the top of the league."
    r = prow(b, e, "", "")
    c = card(b, r, "Stat of the day", [(_num(e[field]), f"{label} this season"), (_num(second[field]), f"2nd: {second['web_name']}"),
                                      (_num(third[field]), f"3rd: {third['web_name']}")], why)
    cap = b.caption(f"📊 Stat of the day: {e['web_name']} leads the league for {label} ({_num(e[field])})", "",
                    f"2. {second['web_name']} {_num(second[field])}", f"3. {third['web_name']} {_num(third[field])}", "", "Surprised? 👇")
    return Post("stat_of_day", key, [single(b, gw_meta(b), c)], cap, f"Stat of the day: {e['web_name']}, {label}")


def versus(b, key: str):
    pairs = []
    for et in (3, 4, 2):
        top = b.by_ownership([e for e in usable(b) if e["element_type"] == et])[:10]
        pairs += [(x, y) for x, y in zip(top, top[1:]) if abs(x["now_cost"] - y["now_cost"]) <= 10 and x["team"] != y["team"]]
    if not pairs:
        return Skip("versus", key, "no fair pairs")
    x, y = day_pick(b, pairs)
    opp = opponents(b)
    stats = [("Form", "form", 1), ("Points this season", "total_points", 1), ("Expected pts this GW", "ep_next", 1),
             ("Goal threat per 90", "expected_goal_involvements_per_90", 1), ("Owned by %", "selected_by_percent", 0), ("Price £m", "now_cost", -1)]
    rows = []
    for lab, f, better in stats:
        l, r = _f(x[f]), _f(y[f])
        show = (lambda v: f"{v / 10:.1f}") if f == "now_cost" else _num
        win = "" if better == 0 or l == r else ("l" if (l > r) == (better > 0) else "r")
        rows.append({"label": lab, "l": show(l), "r": show(r), "win": win})
    side = lambda e: {"name": e["web_name"], "line": f"{b.fpl.short(e['team'])} · {POS[e['element_type']]} · {opp.get(e['team'], '')}".strip(" ·"),  # noqa: E731
                      "photo": b.img.photo(e), "crest": b.img.badge(e["team"])}
    page = b.page("versus", meta=gw_meta(b), sub="Same position, similar price. Who do you pick?", a=side(x), b=side(y), rows=rows, title="Pick <em>one</em>")
    cap = b.caption(f"🆚 {x['web_name']} or {y['web_name']}?", "", f"{x['web_name']}: form {x['form']}, {x['total_points']} pts, £{b.price(x)}m",
                    f"{y['web_name']}: form {y['form']}, {y['total_points']} pts, £{b.price(y)}m", "", "Comment your pick 👇")
    return Post("versus", key, [page], cap, f"{x['web_name']} v {y['web_name']}")


# ---- pitch XIs ----------------------------------------------------------------------------------------
def _xi(pool: list[dict], metric) -> list[dict]:
    """Best legal XI by a metric: 1 GK, 3-5 DEF, 2-5 MID, 1-3 FWD, at most three per club."""
    ranked = sorted(pool, key=lambda e: -metric(e))
    team, clubs, lines = [], defaultdict(int), defaultdict(int)
    cap = {1: 1, 2: 5, 3: 5, 4: 3}

    def take(e) -> bool:
        if e in team or clubs[e["team"]] >= 3 or lines[e["element_type"]] >= cap[e["element_type"]]:
            return False
        team.append(e)
        clubs[e["team"]] += 1
        lines[e["element_type"]] += 1
        return True
    for et, need in ((1, 1), (2, 3), (3, 2), (4, 1)):      # the minimum in every line first
        for e in ranked:
            if lines[et] >= need:
                break
            if e["element_type"] == et:
                take(e)
    for e in ranked:                                         # then the best of the rest
        if len(team) >= 11:
            break
        if e["element_type"] != 1:
            take(e)
    return team


def _pitch(b, kind: str, key: str, team: list[dict], show, total: str, total_label: str, title: str, summary: str, caption: list[str]) -> Post:
    tops = {1: 24, 2: 250, 3: 476, 4: 702}
    best = max(team, key=lambda e: _f(show(e).rstrip("%")))
    lines = defaultdict(list)
    for e in team:
        lines[e["element_type"]].append({"name": e["web_name"], "pts": show(e), "photo": b.img.photo(e), "crest": b.img.badge(e["team"]), "star": e is best})
    nxt = b.fpl.next_event or {"id": "?"}
    page = b.page(kind, gw=nxt["id"], meta=gw_meta(b), total=total, total_label=total_label, title=title,
                  lines=[{"top": tops[k], "players": v} for k, v in sorted(lines.items())])
    return Post(kind, key, [page], b.caption(*caption), summary)


def scout_xi(b, key: str):
    opp = opponents(b)
    team = _xi([e for e in b.fpl.elements if e["status"] == "a" and e["team"] in opp and e["minutes"] > 0], lambda e: _f(e["ep_next"]))
    if len(team) < 11:
        return Skip("scout_xi", key, "no gameweek ahead")
    total = sum(_f(e["ep_next"]) for e in team)
    best = max(team, key=lambda e: _f(e["ep_next"]))
    return _pitch(b, "scout_xi", key, team, lambda e: e["ep_next"], f"{total:.0f}", "EXPECTED", "Scout <em>XI</em>", f"Scout XI: {best['web_name']} leads",
                  [f"🔭 {gw_meta(b)} scout XI: the best team by expected points ({total:.0f})", "",
                   " · ".join(f"{e['web_name']} {e['ep_next']}" for e in sorted(team, key=lambda e: e["element_type"])), "", "How many have you got? 👇"])


def template_xi(b, key: str):
    team = _xi(list(b.fpl.elements), lambda e: _f(e["selected_by_percent"]))
    if len(team) < 11:
        return Skip("template_xi", key, "no players")
    avg = sum(_f(e["selected_by_percent"]) for e in team) / 11
    return _pitch(b, "template_xi", key, team, lambda e: f"{_f(e['selected_by_percent']):.0f}%", f"{avg:.0f}%", "AVG OWNED", "The <em>template</em>",
                  f"Template XI: {team[0]['web_name']}",
                  ["🧬 The template: the most-owned XI in the game", "",
                   " · ".join(f"{e['web_name']} {_f(e['selected_by_percent']):.0f}%" for e in sorted(team, key=lambda e: e["element_type"])), "",
                   "How close is your team to this? 👇"])


def price_week(b, key: str):
    moved = [e for e in b.fpl.elements if e.get("cost_change_event")]
    if len(moved) < 2:
        return Skip("price_week", key, "no price moves this gameweek")

    def row(e):
        d = e["cost_change_event"]
        return {"name": e["web_name"], "pos": POS[e["element_type"]], "own": b.own(e), "price": b.price(e),
                "change": f"{'+' if d > 0 else '−'}£{abs(d) / 10:.1f}m", "crest": b.img.badge(e["team"])}
    risers = [row(e) for e in b.by_ownership([e for e in moved if e["cost_change_event"] > 0])[:6]]
    fallers = [row(e) for e in b.by_ownership([e for e in moved if e["cost_change_event"] < 0])[:6]]
    nxt = b.fpl.next_event or {"id": "?"}
    page = b.page("price_week", gw=nxt["id"], when="this gameweek", risers=risers, fallers=fallers)
    cap = b.caption("📈 Price moves this gameweek", "", "▲ Up: " + (", ".join(f"{r['name']} {r['change']}" for r in risers) or "none"),
                    "▼ Down: " + (", ".join(f"{r['name']} {r['change']}" for r in fallers) or "none"), "", "Did you beat the rises? 👇")
    return Post("price_week", key, [page], cap, f"Price moves this gameweek: {len(risers)} up, {len(fallers)} down")


# ---- past meetings (ESPN) --------------------------------------------------------------------------------
def history(b, key: str):
    nxt = b.fpl.next_event
    if not nxt:
        return Skip("history", key, "season over")
    T = b.fpl.T
    match = {}
    for f in b.fpl.gw_fixtures(nxt["id"]):
        if f.get("kickoff_time"):
            match.setdefault(f["team_h"], (f, f["team_a"], True))
            match.setdefault(f["team_a"], (f, f["team_h"], False))
    pool = sorted([e for e in b.fpl.elements if e["status"] == "a" and e["team"] in match and e["element_type"] in (3, 4) and e["minutes"] > 0],
                  key=lambda e: -_f(e["ep_next"]))[:14]
    found = []
    for e in pool:
        f, opp_id, home = match[e["team"]]
        club, opp = T[e["team"]]["name"], T[opp_id]["name"]
        try:
            event = past.find_event(T[f["team_h"]]["name"], T[f["team_a"]]["name"], parse_time(f["kickoff_time"]))
            games = past.meetings(event) if event else []
            rows = []
            for g in games:
                line = past.player_line(g["id"], club, e)
                if line is None:
                    continue
                club_home = teamnames.score(club, g["home"]) >= teamnames.score(club, g["away"])
                hs, as_ = (b.fpl.short(e["team"]), b.fpl.short(opp_id)) if club_home else (b.fpl.short(opp_id), b.fpl.short(e["team"]))
                if not line["played"]:
                    out = "did not play"
                else:
                    bits = [f"{line['goals']} goal{'s' * (line['goals'] != 1)}"] * bool(line["goals"]) + [f"{line['assists']} assist{'s' * (line['assists'] != 1)}"] * bool(line["assists"])
                    out = " + ".join(bits) or "no goal or assist"
                rows.append({"when": g["date"].strftime("%b %Y"), "score": f"{hs} {g['hs']}–{g['as']} {as_}", "out": out, **line})
        except Exception as exc:  # ESPN being down must not break the other posts
            log.warning("history: %s skipped (%s)", e["web_name"], exc)
            continue
        played = [r for r in rows if r["played"]]      # only the games he played in are shown and counted
        ga = sum(r["goals"] + r["assists"] for r in played)
        if len(played) >= 2 and ga >= 2:
            found.append({"el": e, "opp": b.fpl.short(opp_id), "opp_name": opp, "club": club, "venue": "H" if home else "A", "games": played, "n": len(played),
                          "goals": sum(r["goals"] for r in played), "assists": sum(r["assists"] for r in played), "ga": ga})
    found.sort(key=lambda r: (-r["ga"] / r["n"], -r["ga"]))
    found = found[:4]
    if len(found) < 2:
        return Skip("history", key, "not enough past meetings with data")
    rows, cards = [], []
    for r in found:
        e = r["el"]
        row = prow(b, e, str(r["ga"]), "goals + assists", f"vs {r['opp']} ({r['venue']}) · in his last {r['n']} games against them", chips=False)
        rows.append(row)
        cards.append(card(b, row, f"vs {r['opp_name']}", [(str(r["n"]), "games against them"), (str(r["goals"]), "goals"), (str(r["assists"]), "assists")],
                          f"His games for {r['club']} against {r['opp_name']}, all competitions. A few games, not a prediction.", games=r["games"]))
    return listing(b, "history", key, meta=gw_meta(b), sub="What they did the last times they met this opponent · swipe ➜", rows=rows, cards=cards, ranked=False,
                   title="Old <em>enemies</em>", summary=f"Old enemies: {found[0]['el']['web_name']} v {found[0]['opp']}",
                   caption=["⚔️ Old enemies: their record against this week's opponent", "",
                            *[f"{r['el']['web_name']} v {r['opp_name']}: {r['goals']} goals, {r['assists']} assists in {r['n']} games" for r in found], "",
                            "Past meetings for his current club, all competitions (match data: ESPN).",
                            "A handful of games is a talking point, not a prediction. Does history repeat? 👇"])


KINDS = {f.__name__: f for f in (
    press, hot, differential, budget, bonus_magnets, set_pieces, flops, club_points, fixture_runs, clean_sheets, dgw_alert, deadline,
    player_of_day, stat_of_day, versus, scout_xi, template_xi, price_week, history, quiz,
    _position("gk_picks", 1, "goalkeepers", "Goalkeeper pick"), _position("def_picks", 2, "defenders", "Defender pick"),
    _position("mid_picks", 3, "midfielders", "Midfielder pick"), _position("fwd_picks", 4, "forwards", "Forward pick"))}


def install(builder_cls) -> None:
    """Add these post types to the Builder and register their headlines and templates."""
    for name, fn in KINDS.items():
        setattr(builder_cls, name, fn)
    P.TITLES.update(TITLES)
    P.TEMPLATE.update(TEMPLATE)
