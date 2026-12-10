"""One builder per post type. Each returns a Post (HTML pages + caption) or a Skip (nothing worth posting).

Every number on a post comes straight from the FPL API; captions only repeat what the images show.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .data import FPL, POS, Images, parse_time
from .render import html

BASES = {
    "comic": "_comic.html.j2", "guru": "_guru.html.j2", "clean": "_base.html.j2",
    # close relatives of the two main looks
    "popart": "_comic_pop.html.j2", "manga": "_comic_manga.html.j2",
    "fireball": "_guru_fireball.html.j2", "stadium": "_guru_stadium.html.j2", "tactics": "_guru_tactics.html.j2",
}

# headlines for the comic and guru looks (<em> = the second-colour word, class "down" = red)
TITLES = {
    "price_changes": lambda c: "Power<br><em>surge</em>",
    "price_watch": lambda c: "Charging <em>up</em>",
    "injuries": lambda c: 'Wounded <em class="down">warriors</em>',
    "roundup": lambda c: f"{c['slot_title']} <em>battles</em>",
    "fixtures": lambda c: f"GW{c['gw']} <em>battles</em>",
    "buy_sell": lambda c: '<em>Recruit</em> · <em class="down">banish</em>',
    "captain": lambda c: "The <em>chosen</em> one",
    "team_of_week": lambda c: f"GW{c['gw']} <em>elite XI</em>",
    "review": lambda c: f"GW{c['gw']} <em>battle report</em>",
    "due_a_haul": lambda c: "About to <em>explode</em>",
    "suspension": lambda c: 'One strike <em class="down">from exile</em>',
}
TEMPLATE = {
    "price_changes": "price_changes.html.j2", "price_watch": "price_watch.html.j2", "injuries": "injuries.html.j2",
    "roundup": "roundup.html.j2", "fixtures": "fixtures.html.j2", "buy_sell": "buysell.html.j2", "captain": "captain.html.j2",
    "team_of_week": "dreamteam.html.j2", "review": "review.html.j2", "due_a_haul": "unlucky.html.j2", "suspension": "suspension.html.j2",
}
CHIPS = {"bboost": "Bench Boost", "freehit": "Free Hit", "wildcard": "Wildcard", "3xc": "Triple Captain", "manager": "Assistant Manager"}


@dataclass
class Post:
    kind: str
    key: str
    pages: list[str]
    caption: str
    summary: str
    state_update: dict = field(default_factory=dict)
    reel: dict | None = None        # set for a Reel: pages[0] is its scene and this holds the timeline


@dataclass
class Skip:
    """Nothing to post; still remember the key (and any snapshot) so it is not retried today."""
    kind: str
    key: str
    reason: str
    state_update: dict = field(default_factory=dict)


class Builder:
    def __init__(self, cfg: dict, state: dict, fpl: FPL, now: datetime | None = None):
        self.cfg, self.state, self.fpl = cfg, state, fpl
        self.now = now or datetime.now(timezone.utc)
        self.tz = ZoneInfo(cfg["display"]["timezone"])
        self.img = Images(fpl)
        self.brand = cfg["brand"]
        self.themes = themes(cfg)
        self.theme = self.themes[0]

    @property
    def base(self) -> str:
        return BASES[self.theme]

    def pick_theme(self, key: str) -> str:
        """The look of a post: the one config "looks" gives its kind, else one picked at random from config "theme"
        (seeded by the post key, so rebuilding the same post gives the same look). All pages of a post share it."""
        kind = key.split(":")[0]
        for look, kinds in (self.cfg.get("looks") or {}).items():      # a fixed look per kind of post, when config says so
            if kind in (kinds or []) and look in BASES:
                self.theme = look
                return look
        self.theme = self.themes[int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(self.themes)]
        return self.theme

    # ---- shared helpers -------------------------------------------------------------------
    def local(self, ts: str | datetime) -> datetime:
        when = parse_time(ts) if isinstance(ts, str) else ts
        return when.astimezone(self.tz)

    def page(self, kind: str, **ctx) -> str:
        ctx = {"brand": self.brand, **ctx}
        if self.base != "_base.html.j2":
            ctx.update(base=self.base, title_html=TITLES[kind](ctx))
        return html(TEMPLATE[kind], **ctx)

    def slides(self, meta: str, cards: list[dict]) -> list[str]:
        """One slide per player (big photo, the call, three numbers, next fixtures), after a post's cover."""
        ctx = {"brand": self.brand, "meta": meta, "total": len(cards) + 1}
        if self.base != "_base.html.j2":
            ctx["base"] = self.base
        return [html("player.html.j2", **ctx, idx=i, **c) for i, c in enumerate(cards, start=2)]

    def next_fx(self, team_id: int, n: int = 4) -> list[dict]:
        """A team's next fixtures as chips: opponent ("a" = away) and FPL difficulty."""
        out = []
        for f in sorted((f for f in self.fpl.fixtures if not f.get("finished") and f.get("event") and team_id in (f["team_h"], f["team_a"])),
                        key=lambda f: (f["event"], f.get("kickoff_time") or "")):
            home = f["team_h"] == team_id
            out.append({"label": self.fpl.short(f["team_a"] if home else f["team_h"]) + ("" if home else " a"),
                        "d": f["team_h_difficulty"] if home else f["team_a_difficulty"]})
        return out[:n]

    def caption(self, *lines: str) -> str:
        body = "\n".join(lines).strip()
        return f"{body}\n\n{self.brand['handle']} · data: official FPL\n" + " ".join(self.cfg.get("hashtags", []))

    @staticmethod
    def own(e: dict) -> str:
        return f"{float(e['selected_by_percent']):.1f}"

    @staticmethod
    def price(e: dict) -> str:
        return f"{e['now_cost'] / 10:.1f}"

    def by_ownership(self, players: list[dict]) -> list[dict]:
        return sorted(players, key=lambda e: -float(e["selected_by_percent"]))

    # ---- daily ------------------------------------------------------------------------------
    def price_changes(self, key: str) -> Post | Skip:
        old = self.state.get("prices") or {}
        snapshot = {str(e["id"]): e["now_cost"] for e in self.fpl.elements}
        if not old:
            return Skip("price_changes", key, "first run: price snapshot saved", {"prices": snapshot})
        moved = [(e, e["now_cost"] - old[str(e["id"])]) for e in self.fpl.elements
                 if str(e["id"]) in old and e["now_cost"] != old[str(e["id"])]]
        if not moved:
            return Skip("price_changes", key, "no price changes", {"prices": snapshot})

        def row(e, d):
            return {"name": e["web_name"], "pos": POS[e["element_type"]], "own": self.own(e), "price": self.price(e),
                    "change": f"{'+' if d > 0 else '−'}£{abs(d) / 10:.1f}m", "crest": self.img.badge(e["team"])}
        risers = [row(e, d) for e, d in sorted([m for m in moved if m[1] > 0], key=lambda m: -float(m[0]["selected_by_percent"]))[:6]]
        fallers = [row(e, d) for e, d in sorted([m for m in moved if m[1] < 0], key=lambda m: -float(m[0]["selected_by_percent"]))[:6]]
        nxt = self.fpl.next_event or {"id": "?"}
        when = self.local(self.now).strftime("%a %d %b")
        page = self.page("price_changes", gw=nxt["id"], when=when, risers=risers, fallers=fallers)
        cap = self.caption(f"💰 Price changes overnight ({when})", "",
                           "▲ Up: " + (", ".join(f"{r['name']} £{r['price']}m" for r in risers) or "none"),
                           "▼ Down: " + (", ".join(f"{r['name']} £{r['price']}m" for r in fallers) or "none"), "",
                           "Did one of yours drop? 👇")
        return Post("price_changes", key, [page], cap, f"Price changes: {len(risers)} up, {len(fallers)} down", {"prices": snapshot})

    @staticmethod
    def _meter(e: dict) -> float:
        pr = e.get("price_change_projections") or []
        try:
            return float(pr[0]["projected_percent"]) if pr else float(e.get("price_change_percent") or 0)
        except (KeyError, TypeError, ValueError):
            return 0.0

    def price_watch(self, key: str) -> Post | Skip:
        pool = [e for e in self.fpl.elements if e["status"] != "u"]
        ups = [e for e in sorted(pool, key=lambda e: -self._meter(e)) if self._meter(e) > 0][:5]
        downs = [e for e in sorted([e for e in pool if float(e["selected_by_percent"]) >= 1], key=self._meter) if self._meter(e) < 0][:5]
        if not ups and not downs:
            return Skip("price_watch", key, "FPL price meter not available")
        row = lambda e: {"name": e["web_name"], "own": self.own(e), "price": self.price(e), "pct": abs(self._meter(e)),  # noqa: E731
                         "crest": self.img.badge(e["team"])}
        when = self.local(self.now).strftime("%a %d %b")
        page = self.page("price_watch", when=when, ups=[row(e) for e in ups], downs=[row(e) for e in downs])
        cap = self.caption("⚡ Price watch for tonight", "",
                           "Closest to rising: " + ", ".join(f"{e['web_name']} ({abs(self._meter(e)):.0f}%)" for e in ups),
                           "Closest to falling: " + ", ".join(f"{e['web_name']} ({abs(self._meter(e)):.0f}%)" for e in downs), "",
                           "100% on FPL's transfer meter = the price changes overnight. Move early or wait? 👇")
        return Post("price_watch", key, [page], cap, "Price watch")

    def new_flags(self) -> list[dict]:
        seen = parse_time(self.state.get("injuries_seen") or "") or (self.now - timedelta(hours=24))
        return [e for e in self.fpl.elements if e["status"] in ("i", "d", "s") and e.get("news_added")
                and parse_time(e["news_added"]) > seen]

    def injuries(self, key: str) -> Post | Skip:
        flags = self.by_ownership(self.new_flags())
        latest = max((e["news_added"] for e in self.fpl.elements if e.get("news_added")), default="")
        if not flags:
            return Skip("injuries", key, "no new flags", {"injuries_seen": latest})
        rows = []
        for e in flags[:6]:
            ch = e["chance_of_playing_next_round"]
            if e["status"] == "s":
                chance, label, cls = "BAN", "suspended", ""
            elif e["status"] == "i" or ch == 0:
                chance, label, cls = "OUT", "injured", ""
            else:
                chance, label, cls = f"{ch}%", "chance to play", "d"
            rows.append({"name": e["web_name"], "team": self.fpl.short(e["team"]), "own": self.own(e), "news": e["news"],
                         "chance": chance, "label": label, "cls": cls, "photo": self.img.photo(e), "crest": self.img.badge(e["team"])})
        nxt = self.fpl.next_event or {"id": "?"}
        page = self.page("injuries", gw=nxt["id"], rows=rows)
        cap = self.caption("🩹 New injury & suspension news", "",
                           *[f"• {r['name']} ({r['team']}): {r['news']}" for r in rows], "",
                           "Who are you benching? 👇")
        return Post("injuries", key, [page], cap, f"Injury news: {len(rows)} players", {"injuries_seen": latest})

    def buy_sell(self, key: str) -> Post | Skip:
        from .model.analysis import analyse
        from .model.picks import plan

        a = analyse(self.fpl.bootstrap, [f for f in self.fpl.fixtures if not f["finished"]],
                    int(self.cfg["fpl"].get("horizon_gws", 4)), self.now)
        if a is None:
            return Skip("buy_sell", key, "no upcoming gameweek")
        recent = set(self.state.get("recent_calls") or [])
        p = plan(a, "transfers", self.cfg["fpl"], exclude=recent, n_buy=3, n_sell=3)
        if not p.buys:
            return Skip("buy_sell", key, "no buys")

        def row(c, side):
            pl, el = c.player, self.fpl.E[c.player.id]
            return {"name": pl.name, "team": pl.team, "pos": pl.pos, "price": f"{pl.price:.1f}",
                    "why": " · ".join(c.facts[:2]), "facts": c.facts, "side": side, "form": f"{pl.form:.1f}", "ppg": f"{pl.ppg:.1f}",
                    "own": f"{pl.ownership:.1f}", "moved": f"{(pl.transfers_in if side == 'up' else pl.transfers_out):,}",
                    "photo": self.img.photo(el), "crest": self.img.badge(el["team"]),
                    "fx": [{"label": f"{f.opponent}{'' if f.home else ' a'}", "d": f.difficulty} for f in pl.fixtures[:4]],
                    "stat": f"{pl.projected:.1f}" if side == "up" else f"{pl.form:.1f}",
                    "stat_label": f"pts {p.gw_range}" if side == "up" else "form now"}
        buys, sells = [row(c, "up") for c in p.buys], [row(c, "down") for c in p.sells]
        page = self.page("buy_sell", gw=p.gw, gw_range=p.gw_range, buys=buys, sells=sells)

        def card(r, i, n):
            up = r["side"] == "up"
            last = ({"num": r["stat"], "label": f"projected points {p.gw_range}"} if up else {"num": r["own"] + "%", "label": "of managers still own him"})
            return {"kicker": f"{'Recruit' if up else 'Banish'} {i} of {n}", "tone": "" if up else "down", "name": r["name"],
                    "line": f"{r['team']} · {r['pos']} · £{r['price']}m", "photo": r["photo"], "crest": r["crest"], "fx": r["fx"],
                    "boxes": [{"num": r["moved"], "label": f"managers {'bought' if up else 'sold'} him this week"},
                              {"num": r["form"], "label": f"form now · season average {r['ppg']}"}, last],
                    "why": ("Managers are piling in and the numbers back it." if up else "Fit, but the points have dried up and his owners are leaving.")}
        cards = [card(r, i, len(buys)) for i, r in enumerate(buys, 1)] + [card(r, i, len(sells)) for i, r in enumerate(sells, 1)]
        pages = [page] + self.slides(f"GW{p.gw}", cards)
        cap = self.caption(f"🟢 Recruit · 🔴 Banish ({p.gw_range})", "",
                           *[f"BUY {b['name']} ({b['team']}, £{b['price']}m): {b['stat']} projected pts" for b in buys],
                           *[f"SELL {s['name']} ({s['team']}): {s['why']}" for s in sells], "",
                           "Buys: managers are buying them and the numbers back it. Sells: fit players whose form has dropped "
                           "and who are being sold right now. Agree? 👇")
        ids = [c.player.id for c in p.cards]
        return Post("buy_sell", key, pages, cap, "Buy / sell", {"recent_calls": ids})

    # ---- gameweek ---------------------------------------------------------------------------
    def fixtures(self, key: str) -> Post | Skip:
        nxt = self.fpl.next_event
        if not nxt:
            return Skip("fixtures", key, "season over")
        days: dict[str, list] = defaultdict(list)
        for f in self.fpl.gw_fixtures(nxt["id"]):
            if not f["kickoff_time"]:
                continue
            t = self.local(f["kickoff_time"])
            days[t.strftime("%A %d %b")].append({"time": t.strftime("%H:%M"), "h": self.fpl.short(f["team_h"]), "a": self.fpl.short(f["team_a"]),
                                                 "h_crest": self.img.badge(f["team_h"]), "a_crest": self.img.badge(f["team_a"]),
                                                 "h_fdr": f["team_h_difficulty"], "a_fdr": f["team_a_difficulty"]})
        deadline = self.local(nxt["deadline_time"]).strftime("%a %H:%M")
        page = self.page("fixtures", gw=nxt["id"], deadline=deadline, days=[{"label": d, "games": g} for d, g in days.items()])
        lines = [f"{d}: " + ", ".join(f"{g['h']}–{g['a']} {g['time']}" for g in games) for d, games in days.items()]
        cap = self.caption(f"🏟️ GW{nxt['id']} fixtures", f"⏰ Deadline: {deadline}", "", *lines, "",
                           "Which fixture are you targeting? 👇")
        return Post("fixtures", key, [page], cap, f"GW{nxt['id']} fixtures")

    def captain(self, key: str) -> Post | Skip:
        nxt = self.fpl.next_event
        if not nxt:
            return Skip("captain", key, "season over")
        opp = defaultdict(list)
        for f in self.fpl.gw_fixtures(nxt["id"]):
            opp[f["team_h"]].append(f"{self.fpl.short(f['team_a'])} (H)")
            opp[f["team_a"]].append(f"{self.fpl.short(f['team_h'])} (A)")
        caps = sorted([e for e in self.fpl.elements if e["status"] == "a" and opp.get(e["team"])],
                      key=lambda e: -float(e["ep_next"] or 0))[:5]
        if not caps:
            return Skip("captain", key, "no candidates")

        def row(e):
            return {"name": e["web_name"], "fixture": "vs " + " + ".join(opp[e["team"]]), "ep": e["ep_next"], "team_id": e["team"],
                    "team": self.fpl.short(e["team"]), "pos": POS[e["element_type"]], "price": self.price(e), "form": e["form"], "own": self.own(e),
                    "xgi": f"{float(e['expected_goal_involvements_per_90']):.2f}",
                    "photo": self.img.photo(e), "crest": self.img.badge(e["team"]),
                    "why": f"Form {e['form']} · xGI per 90 {float(e['expected_goal_involvements_per_90']):.2f} · {self.own(e)}% owned"}
        top = row(caps[0])
        deadline = self.local(nxt["deadline_time"]).strftime("%a %H:%M")
        rows = [row(e) for e in caps]
        page = self.page("captain", gw=nxt["id"], deadline=deadline, top=top, rest=rows[1:], bubble="Captain me!")
        cards = [{"kicker": "Our captain" if i == 1 else f"Captain pick {i}", "tone": "", "name": r["name"], "rank": f"#{i}",
                  "line": f"{r['team']} · {r['pos']} · £{r['price']}m · {r['fixture']}", "photo": r["photo"], "crest": r["crest"],
                  "fx": self.next_fx(r["team_id"]),
                  "boxes": [{"num": r["ep"], "label": "expected points this gameweek"}, {"num": r["form"], "label": "form"},
                            {"num": r["own"] + "%", "label": "of managers own him"}],
                  "why": f"{r['xgi']} expected goal involvements every 90 minutes."} for i, r in enumerate(rows, 1)]
        pages = [page] + self.slides(f"GW{nxt['id']} captain", cards)
        cap = self.caption(f"👑 GW{nxt['id']} captain: {top['name']} {top['fixture']}", f"{top['ep']} expected points (official FPL)", "",
                           *[f"{i}. {e['web_name']} — {e['ep_next']} pts" for i, e in enumerate(caps[1:], start=2)], "",
                           f"⏰ Deadline {deadline}. Who's wearing your armband? 👇")
        return Post("captain", key, pages, cap, f"Captain: {top['name']}")

    def suspension(self, key: str) -> Post | Skip:
        risk = self.by_ownership([e for e in self.fpl.elements
                                  if any(r.get("property") == "suspension_risk" for r in e.get("scout_risks") or [])])
        if not risk:
            return Skip("suspension", key, "nobody at risk")
        nxt = self.fpl.next_event or {"id": "?"}
        rows = [{"name": e["web_name"], "team": self.fpl.short(e["team"]), "own": self.own(e), "crest": self.img.badge(e["team"])} for e in risk[:14]]
        page = self.page("suspension", gw=nxt["id"], rows=rows)
        cap = self.caption("🟨 One more yellow = a one-match ban", "", ", ".join(f"{r['name']} ({r['team']})" for r in rows), "",
                           "Keep them or sell before the ban? 👇")
        return Post("suspension", key, [page], cap, f"Suspension watch: {len(rows)} players")

    def roundup(self, key: str, kickoff: str) -> Post | Skip:
        games = [f for f in self.fpl.fixtures if f["kickoff_time"] == kickoff]
        if not games:
            return Skip("roundup", key, "no matches")
        gw = games[0]["event"]
        E, live = self.fpl.E, self.fpl.live(gw)

        def names(rows):
            return ", ".join(f"{E[s['element']]['web_name']}{' ×' + str(s['value']) if s['value'] > 1 else ''}" for s in rows)
        out = []
        for f in games:
            st = {s["identifier"]: s for s in f.get("stats") or []}
            pick = lambda k: (st.get(k) or {}).get("h", []) + (st.get(k) or {}).get("a", [])  # noqa: E731
            cs = []
            for tid, conceded in ((f["team_h"], f["team_a_score"]), (f["team_a"], f["team_h_score"])):
                if conceded == 0:
                    backs = [E[i]["web_name"] for i, s in live.items() if E[i]["team"] == tid and E[i]["element_type"] in (1, 2) and s["minutes"] >= 60]
                    cs.append(f"{self.fpl.short(tid)}: " + ", ".join(backs[:5]))
            bonus = sorted(pick("bonus"), key=lambda s: -s["value"]) or provisional_bonus(pick("bps"))
            out.append({"h": self.fpl.short(f["team_h"]), "a": self.fpl.short(f["team_a"]), "hs": f["team_h_score"], "as_": f["team_a_score"],
                        "h_crest": self.img.badge(f["team_h"]), "a_crest": self.img.badge(f["team_a"]),
                        "goals": names(pick("goals_scored")), "assists": names(pick("assists")), "cs": " · ".join(cs),
                        "bonus": [{"v": s["value"], "n": E[s["element"]]["web_name"]} for s in bonus]})
        k = self.local(kickoff)
        chunks = [out[i:i + 4] for i in range(0, len(out), 4)]  # four matches fit on a page; more become a carousel
        pages = [self.page("roundup", gw=gw, slot=k.strftime("%a %H:%M"), slot_title=k.strftime("%H:%M"), n=len(out), games=chunk,
                           page=i, pages=len(chunks)) for i, chunk in enumerate(chunks, start=1)]
        lines = [f"{g['h']} {g['hs']}–{g['as_']} {g['a']}" + (f" | ⚽ {g['goals']}" if g["goals"] else "") for g in out]
        cap = self.caption(f"⚔️ GW{gw} · {k.strftime('%H:%M')} kick-offs: FPL returns", "", *lines, "",
                           "Bonus is provisional until FPL confirms it. Who returned for you? 👇")
        return Post("roundup", key, pages, cap, f"Round-up {k.strftime('%a %H:%M')}: {len(out)} matches")

    def team_of_week(self, key: str, gw: int) -> Post | Skip:
        dream = self.fpl.dream_team(gw)
        if not dream.get("team"):
            return Skip("team_of_week", key, "no dream team yet")
        E = self.fpl.E
        lines = defaultdict(list)
        for t in dream["team"]:
            el = E[t["element"]]
            lines[el["element_type"]].append({"name": el["web_name"], "pts": t["points"], "photo": self.img.photo(el),
                                              "crest": self.img.badge(el["team"]), "star": t["element"] == dream["top_player"]["id"]})
        tops = {1: 24, 2: 250, 3: 476, 4: 702}
        total = sum(t["points"] for t in dream["team"])
        page = self.page("team_of_week", gw=gw, total=total, lines=[{"top": tops[k], "players": v} for k, v in sorted(lines.items())])
        star = E[dream["top_player"]["id"]]["web_name"]
        cap = self.caption(f"🦸 GW{gw} elite XI: {total} points", f"⭐ Top scorer: {star} ({dream['top_player']['points']} pts)", "",
                           " · ".join(f"{p['name']} {p['pts']}" for k in sorted(lines) for p in lines[k]), "",
                           "How many did you own? 👇")
        return Post("team_of_week", key, [page], cap, f"Team of GW{gw}")

    def review(self, key: str, gw: int) -> Post | Skip:
        ev, E, live = self.fpl.event(gw), self.fpl.E, self.fpl.live(gw)
        if not ev.get("most_captained") or not ev.get("top_element"):
            return Skip("review", key, "gameweek data incomplete")
        cap_el, top = E[ev["most_captained"]], E[ev["top_element"]]
        flops = [e for e in self.by_ownership(self.fpl.elements)[:15] if live.get(e["id"], {}).get("total_points", 99) <= 2][:6]
        chips = [{"name": CHIPS.get(c["chip_name"], c["chip_name"]), "n": f"{c['num_played']:,}"} for c in ev.get("chip_plays", [])]
        ctx = dict(gw=gw, avg=ev["average_entry_score"], high=ev["highest_score"],
                   cap={"name": cap_el["web_name"], "pts": live[cap_el["id"]]["total_points"]},
                   top={"name": top["web_name"], "pts": live[top["id"]]["total_points"], "own": self.own(top)},
                   flops=[{"name": e["web_name"], "own": self.own(e), "pts": live[e["id"]]["total_points"], "crest": self.img.badge(e["team"])} for e in flops],
                   chips=chips)
        page = self.page("review", **ctx)
        cap = self.caption(f"📊 GW{gw} battle report", f"Average: {ctx['avg']} · Highest: {ctx['high']}",
                           f"Most captained: {ctx['cap']['name']} ({ctx['cap']['pts']} pts)",
                           f"Player of the week: {ctx['top']['name']} ({ctx['top']['pts']} pts)", "",
                           "How did you score? 👇")
        return Post("review", key, [page], cap, f"GW{gw} review")

    def due_a_haul(self, key: str, gw: int) -> Post | Skip:
        att = [e for e in self.fpl.elements if e["element_type"] in (3, 4) and e["minutes"] >= 600]
        gap = lambda e: float(e["expected_goal_involvements"]) - (e["goals_scored"] + e["assists"])  # noqa: E731
        due = [e for e in sorted(att, key=lambda e: -gap(e)) if gap(e) >= 1][:5]
        if not due:
            return Skip("due_a_haul", key, "nobody due")
        mx = max(float(e["expected_goal_involvements"]) for e in due) or 1
        rows = [{"name": e["web_name"], "team": self.fpl.short(e["team"]), "price": self.price(e), "own": self.own(e),
                 "photo": self.img.photo(e), "crest": self.img.badge(e["team"]), "team_id": e["team"], "pos": POS[e["element_type"]],
                 "xgi": f"{float(e['expected_goal_involvements']):.1f}", "ga": e["goals_scored"] + e["assists"],
                 "xw": round(100 * float(e["expected_goal_involvements"]) / mx), "rw": round(100 * (e["goals_scored"] + e["assists"]) / mx),
                 "gap": f"{gap(e):.1f}"} for e in due]
        page = self.page("due_a_haul", gw=gw, rows=rows)
        cards = [{"kicker": "About to explode", "tone": "", "name": r["name"], "rank": f"#{i}",
                  "line": f"{r['team']} · {r['pos']} · £{r['price']}m · {r['own']}% owned", "photo": r["photo"], "crest": r["crest"],
                  "fx": self.next_fx(r["team_id"]),
                  "boxes": [{"num": "+" + r["gap"], "label": "goals + assists he is owed"}, {"num": r["xgi"], "label": "expected goals + assists"},
                            {"num": str(r["ga"]), "label": "actual goals + assists"}],
                  "why": "The chances are there. Returns usually follow, but nothing is guaranteed."} for i, r in enumerate(rows, 1)]
        pages = [page] + self.slides(f"After GW{gw}", cards)
        cap = self.caption("💥 About to explode", "Creating far more than they've scored this season:", "",
                           *[f"{r['name']} ({r['team']}, £{r['price']}m): {r['xgi']} expected vs {r['ga']} actual goals + assists" for r in rows], "",
                           "Buy before it turns? 👇")
        return Post("due_a_haul", key, pages, cap, "Due a haul")


def themes(cfg: dict) -> list[str]:
    """config "theme": one look ("comic"), or a list to shuffle between ([comic, guru])."""
    value = cfg.get("theme") or "comic"
    names = [value] if isinstance(value, str) else list(value)
    bad = [n for n in names if n not in BASES]
    if bad:
        raise ValueError(f"unknown theme {bad}: use {', '.join(BASES)}")
    return names


def provisional_bonus(bps: list[dict]) -> list[dict]:
    """FPL bonus from the BPS table: 3-2-1, ties share the higher award and push the next one down."""
    groups: dict[int, list[dict]] = defaultdict(list)
    for s in bps:
        groups[s["value"]].append(s)
    out, place = [], 0
    for value in sorted(groups, reverse=True):
        if place >= 3:
            break
        award = (3, 2, 1)[place]
        out += [{"value": award, "element": s["element"]} for s in groups[value]]
        place += len(groups[value])
    return out


from . import more as _more  # noqa: E402  (more post types, added onto the Builder)

_more.install(Builder)
