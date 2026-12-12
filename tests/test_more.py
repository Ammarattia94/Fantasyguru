from datetime import datetime, timezone

import pytest

from fantasyguru import more, schedule
from fantasyguru.history import _same
from fantasyguru.posts import BASES, TEMPLATE, TITLES
from fantasyguru.render import html

BRAND = {"name": "Fantasy Guru", "handle": "@x"}
SCH = {"price_changes": "09:30", "injuries": "13:00", "buy_sell": "18:00", "price_watch": "21:00", "fixtures_hours_before": 72, "fixtures_after": "12:00",
       "suspension_hours_before": 30, "suspension_after": "15:00", "captain_hours_before": 6, "review": "10:00", "team_of_week": "14:00",
       "due_a_haul": "19:00"}


class FakeFPL:
    fixtures, elements = [], []
    last_finished = None

    def __init__(self, deadline="2026-12-12T13:30:00Z"):
        self.next_event = {"id": 15, "deadline_time": deadline}


def due(now, state=None, fixtures=(), **extra):
    cfg = {"display": {"timezone": "Africa/Cairo"}, "schedule": {**SCH, **extra}}
    fpl = FakeFPL()
    fpl.fixtures = list(fixtures)
    return [k for k, _, _ in schedule.due(cfg, state or {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z"}, fpl, now)]


def test_every_new_post_type_has_a_headline_and_a_template():
    assert set(more.KINDS) <= set(TITLES) and set(more.KINDS) <= set(TEMPLATE)
    assert set(more.KINDS) <= set(schedule.ORDER)


def test_daily_weekly_and_deadline_posts_become_due():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)     # Thursday 14:00 in Cairo, 49.5 hours before the deadline
    kinds = due(now, daily={"stat_of_day": "11:00", "versus": "20:00"}, weekly={"set_pieces": "Thu 12:00", "hot": "Mon 12:00"},
                before_deadline={"history": 60, "deadline": 3})
    assert "stat_of_day" in kinds and "versus" not in kinds
    assert "set_pieces" in kinds and "hot" not in kinds
    assert "history" in kinds and "deadline" not in kinds


def test_posts_are_spaced_out_and_quiet_at_night():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    recent = {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z", "posts": [{"at": "2026-12-10T11:40:00Z"}]}
    assert due(now, recent, min_gap_minutes=50) == []
    assert "price_changes" in due(now, recent, min_gap_minutes=10)
    assert due(now, quiet_hours=["13:00", "15:00"]) == [] and due(now) != []
    from datetime import time
    assert schedule._in_window(time(3, 0), time(0, 30), time(9, 0)) and schedule._in_window(time(23, 50), time(23, 0), time(9, 0))
    assert not schedule._in_window(time(12, 0), time(23, 0), time(9, 0))
    last_call = datetime(2026, 12, 12, 11, 30, tzinfo=timezone.utc)   # two hours before the deadline
    assert "captain" in due(last_call, recent | {"posts": [{"at": "2026-12-12T11:20:00Z"}]}, min_gap_minutes=50)


def test_best_xi_is_a_legal_team():
    pool = [{"id": i, "team": i % 8, "element_type": et, "v": 100 - i} for i, et in enumerate([1, 1] + [2] * 8 + [3] * 8 + [4] * 6)]
    team = more._xi(pool, lambda e: e["v"])
    count = lambda et: sum(e["element_type"] == et for e in team)  # noqa: E731
    assert len(team) == 11 and count(1) == 1 and 3 <= count(2) <= 5 and 2 <= count(3) <= 5 and 1 <= count(4) <= 3
    assert max(sum(e["team"] == t for e in team) for t in range(8)) <= 3


def test_player_names_match_only_when_sure():
    haaland = {"first_name": "Erling", "second_name": "Haaland", "web_name": "Haaland"}
    assert _same(haaland, {"displayName": "Erling Haaland"})
    assert _same({"first_name": "João Pedro", "second_name": "Junqueira de Jesus", "web_name": "João Pedro"}, {"displayName": "João Pedro"})
    assert not _same(haaland, {"displayName": "Phil Foden"})
    assert not _same(haaland, {"displayName": ""})


@pytest.mark.parametrize("base", sorted(set(BASES.values())))
def test_the_shared_designs_render_in_every_look(base):
    row = {"name": "Haaland", "small": "MCI · FWD · £15.8m", "note": "vs CHE (H)", "num": "8.2", "label": "expected pts", "tone": "", "photo": "", "crest": "",
           "chips": [{"label": "CHE", "d": 4}], "lines": [("Rodri:", "Knock")]}
    page = html("list.html.j2", brand=BRAND, base=base, title_html="On <em>fire</em>", meta="GW15", sub="x", rows=[row], ranked=True, pics=True)
    assert "Haaland" in page and "Rodri:" in page
    side = {"name": "Salah", "line": "LIV · MID", "photo": "", "crest": ""}
    page = html("versus.html.j2", brand=BRAND, base=base, title_html="Pick <em>one</em>", meta="GW15", sub="x", a=side, b=side,
                rows=[{"label": "Form", "l": "8.2", "r": "6.1", "win": "l"}])
    assert "Salah" in page and "win" in page
    page = html("player.html.j2", brand=BRAND, base=base, meta="GW15", kicker="vs Chelsea", tone="", name="Haaland", line="MCI", photo="", crest="", rank="",
                boxes=[{"num": "3", "label": "goals"}], fx=[], why="x", games=[{"when": "Apr 2026", "score": "CHE 0–3 MCI", "out": "2 goals", "played": True}])
    assert "CHE 0–3 MCI" in page and "/" not in page.split('class="meta">')[1].split("<")[0]


def test_a_daily_limit_stops_everything_but_the_urgent_posts():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    busy = {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z", "posts": [{"at": f"2026-12-10T{h:02d}:00:00Z"} for h in (7, 8, 9)]}
    assert due(now, busy, max_posts_per_day=3) == []
    assert "price_changes" in due(now, busy, max_posts_per_day=4)


def test_match_days_get_a_higher_limit():
    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    busy = {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z", "posts": [{"at": f"2026-12-10T{h:02d}:00:00Z"} for h in (7, 8, 9)]}
    game = [{"kickoff_time": "2026-12-10T20:00:00Z", "finished": False, "finished_provisional": False}]
    assert due(now, busy, max_posts_per_day=3, max_posts_match_day=6) == []
    assert "price_changes" in due(now, busy, fixtures=game, max_posts_per_day=3, max_posts_match_day=6)


def test_each_kind_of_post_has_its_own_look():
    from fantasyguru.config import load_config
    from fantasyguru.posts import Builder
    cfg = load_config()
    listed = [k for kinds in cfg["looks"].values() for k in kinds]
    assert len(listed) == len(set(listed)) and set(cfg["looks"]) <= set(BASES)
    b = Builder.__new__(Builder)
    b.cfg, b.themes = cfg, ["comic"]
    assert b.pick_theme("captain:15") == "guru" and b.pick_theme("stat_of_day:2026-12-10") == "tactics"
    assert b.pick_theme("something_new:1") == "comic"


def test_quiz_numbers_are_distinct_and_keep_the_right_one():
    import random
    from fantasyguru import quiz
    for seed in range(30):
        nums = quiz._numbers(random.Random(seed), 150, 12, 30, floor=30)
        assert 150 in nums and len(set(nums)) == 3 and min(nums) >= 30


def test_the_quiz_reel_scene_renders_with_its_timeline():
    from fantasyguru import video
    tl = video.quiz_timeline()
    q = {"kicker": "Season 2024/25", "question": "Who scored the most goals in 2024/25?", "hero": "", "hero_name": "", "fact": "Isak: 23 goals",
         "options": [{"letter": l, "label": n, "sub": "x", "photo": "", "value": "9 goals", "correct": l == "B"} for l, n in zip("ABC", ("Rogers", "Isak", "Mbeumo"))]}
    page = html("reel_quiz.html.j2", q=q, timeline=tl, handle="@x", look="manga")
    assert "window.seek" in page and page.count('class="opt ink"') == 3 and tl["reveal"] < tl["dur"] and tl["cover"] < tl["count"]


def test_post_stats_come_from_instagram_and_insights_are_optional():
    import httpx
    from fantasyguru.instagram import Instagram

    def handler(request):
        if request.url.path.endswith("/insights"):
            return httpx.Response(400, json={"error": {"message": "no permission"}})
        return httpx.Response(200, json={"like_count": 12, "comments_count": 3, "id": "9"})

    ig = Instagram("1", "EAAtoken", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert ig.media_stats("9") == {"likes": 12, "comments": 3}


def test_no_buying_advice_while_a_gameweek_is_being_played():
    now = datetime(2026, 12, 12, 16, 30, tzinfo=timezone.utc)       # Saturday 18:30 in Cairo, after the 15:30 deadline
    cfg = {"display": {"timezone": "Africa/Cairo"}, "schedule": {**SCH, "daily": {"versus": "18:00"}, "hold_while_live": ["buy_sell", "versus"]}}
    state = {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z"}
    fpl = FakeFPL(deadline="2026-12-19T13:30:00Z")
    fpl.bootstrap = {"events": [{"id": 15, "is_current": True, "deadline_time": "2026-12-12T13:30:00Z"}]}
    fpl.fixtures = [{"event": 15, "kickoff_time": "2026-12-12T15:00:00Z", "finished": False, "finished_provisional": False},
                    {"event": 15, "kickoff_time": "2026-12-14T20:00:00Z", "finished": False, "finished_provisional": False}]
    kinds = [k for k, _, _ in schedule.due(cfg, state, fpl, now)]
    assert "buy_sell" not in kinds and "versus" not in kinds and "price_changes" in kinds
    for g in fpl.fixtures:                                            # every match over: the advice comes back
        g["finished_provisional"] = True
    kinds = [k for k, _, _ in schedule.due(cfg, state, fpl, now)]
    assert "buy_sell" in kinds and "versus" in kinds


def test_team_news_goes_out_before_the_deadline_never_after():
    # GW15 on 12 Dec 2026: deadline 15:30 Cairo; press was due at 16:30 and went out an hour after the deadline
    cfg = {"display": {"timezone": "Africa/Cairo"},
           "schedule": {**SCH, "daily": {"press": "16:30", "quiz": "14:00"}, "hold_while_live": ["press"], "deadline_day_early": {"press": 3}}}
    state = {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z"}
    fpl = FakeFPL(deadline="2026-12-12T13:30:00Z")
    fpl.bootstrap = {"events": [{"id": 14, "is_current": True, "deadline_time": "2026-12-05T13:30:00Z"}]}
    fpl.fixtures = [{"event": 14, "kickoff_time": "2026-12-08T20:00:00Z", "finished": True, "finished_provisional": True}]
    kinds = lambda now: [k for k, _, _ in schedule.due(cfg, state, fpl, now)]  # noqa: E731
    assert "press" not in kinds(datetime(2026, 12, 12, 10, 29, tzinfo=timezone.utc))   # 12:29 Cairo
    assert "press" in kinds(datetime(2026, 12, 12, 10, 30, tzinfo=timezone.utc))       # 12:30 = deadline - 3 h
    assert "quiz" in kinds(datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc))         # other daily posts keep their time
    # the deadline passed but FPL still shows GW15 as next: no press
    assert "press" not in kinds(datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc))
    # FPL moved on: GW15 is being played, GW16 is next week -> press waits for the matches
    fpl.next_event = {"id": 16, "deadline_time": "2026-12-19T11:00:00Z"}
    fpl.bootstrap = {"events": [{"id": 15, "is_current": True, "deadline_time": "2026-12-12T13:30:00Z"}]}
    fpl.fixtures = [{"event": 15, "kickoff_time": "2026-12-12T15:00:00Z", "finished": False, "finished_provisional": False}]
    assert "press" not in kinds(datetime(2026, 12, 12, 14, 30, tzinfo=timezone.utc))
    # a normal day with no deadline and no matches: 16:30 as before
    fpl.fixtures[0].update(finished=True, finished_provisional=True)
    assert "press" not in kinds(datetime(2026, 12, 15, 14, 29, tzinfo=timezone.utc))
    assert "press" in kinds(datetime(2026, 12, 15, 14, 30, tzinfo=timezone.utc))


def test_an_fpl_hiccup_is_tried_again_and_does_not_fail_the_check(monkeypatch, capsys):
    import httpx
    from fantasyguru import __main__ as cli, data

    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return httpx.Response(403 if len(calls) < 3 else 200, json={"ok": 1}, request=httpx.Request("GET", url))
    monkeypatch.setattr(data.httpx, "get", fake_get)
    monkeypatch.setattr(data.time, "sleep", lambda s: None)
    assert data.get("bootstrap-static/") == {"ok": 1} and len(calls) == 3       # two refusals, then an answer

    monkeypatch.setattr(data.httpx, "get", lambda url, **kw: httpx.Response(403, request=httpx.Request("GET", url)))
    with pytest.raises(httpx.HTTPStatusError):
        data.get("bootstrap-static/")
    monkeypatch.setattr(data.httpx, "get", lambda url, **kw: httpx.Response(404, request=httpx.Request("GET", url)))
    with pytest.raises(httpx.HTTPStatusError):                                    # a real "not found" is not tried again
        data.get("element-summary/1/")

    monkeypatch.setattr(cli, "has_instagram", lambda: True)
    monkeypatch.setattr(data.FPL, "load", classmethod(lambda cls: data.get("bootstrap-static/")))
    monkeypatch.setattr(data.httpx, "get", lambda url, **kw: httpx.Response(403, request=httpx.Request("GET", url)))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    import argparse
    assert cli.cmd_check(argparse.Namespace(dry_run=False, kind="")) == 0
    assert "run=false" in capsys.readouterr().out


def test_the_advice_of_the_week_follows_the_deadline_and_waits_for_the_matches():
    cfg = {"display": {"timezone": "Africa/Cairo"},
           "schedule": {**SCH, "buy_sell": None, "gameweek": {"buy_sell": "D-1 19:00", "versus": "D-2 20:00"}}}
    state = {"done": {}, "injuries_seen": "2099-01-01T00:00:00Z"}
    fpl = FakeFPL(deadline="2026-12-19T11:00:00Z")                     # Saturday 13:00 Cairo
    fpl.bootstrap = {"events": [{"id": 15, "is_current": True, "deadline_time": "2026-12-12T13:30:00Z"}]}
    fpl.fixtures = [{"event": 15, "kickoff_time": "2026-12-14T20:00:00Z", "finished": True, "finished_provisional": True}]
    kinds = lambda now: [k for k, _, _ in schedule.due(cfg, state, fpl, now)]  # noqa: E731
    assert "versus" not in kinds(datetime(2026, 12, 17, 17, 59, tzinfo=timezone.utc))   # Thursday 19:59
    assert "versus" in kinds(datetime(2026, 12, 17, 18, 0, tzinfo=timezone.utc))        # Thursday 20:00
    assert "buy_sell" in kinds(datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc))      # Friday 19:00
    assert "buy_sell" not in kinds(datetime(2026, 12, 19, 11, 1, tzinfo=timezone.utc))  # deadline passed: dropped
    fpl.fixtures[0].update(finished=False, finished_provisional=False)                  # matches still going on
    assert "buy_sell" not in kinds(datetime(2026, 12, 18, 17, 0, tzinfo=timezone.utc))
    assert schedule.gameweek_slot("2026-12-29T18:00:00Z", "D 09:00", schedule.ZoneInfo("Africa/Cairo")).isoformat() == "2026-12-29T09:00:00+02:00"
