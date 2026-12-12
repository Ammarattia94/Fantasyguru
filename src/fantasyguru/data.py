"""Everything comes from the official Fantasy Premier League API and the Premier League's own image server.

Photos follow one rule: the right player and his current club only. A player photo is used only if it is
the official FPL photo for that player and the file was put up this season (an older file can show a
former club's kit). Otherwise the post shows the club badge instead.
"""
from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from .config import USER_AGENT

log = logging.getLogger(__name__)

API = "https://fantasy.premierleague.com/api"
PHOTO = "https://resources.premierleague.com/premierleague{yy}/photos/players/{size}/{code}.png"
BADGE = "https://resources.premierleague.com/premierleague/badges/100/t{code}.png"
POS = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}


RETRY_STATUS = {403, 429, 500, 502, 503, 504}   # FPL's firewall and its "the game is being updated" moments pass
RETRY_WAITS = (5, 15, 30)                       # seconds between the four tries


def get(path: str, timeout: float = 30.0):
    """GET one FPL API path. A refusal (403 on 10 Dec 2026), a rate limit, a server error or a timeout is tried again
    three times before it is raised: one hiccup should not fail a run."""
    for wait in (*RETRY_WAITS, None):
        try:
            r = httpx.get(f"{API}/{path}", timeout=timeout, headers={"User-Agent": USER_AGENT})
            if r.status_code not in RETRY_STATUS:
                r.raise_for_status()
                return r.json()
            problem: Exception = httpx.HTTPStatusError(f"{r.status_code} from FPL for {path}", request=r.request, response=r)
        except httpx.TransportError as exc:
            problem = exc
        if wait is None:
            raise problem
        log.warning("FPL %s: %s; trying again in %ss", path, problem, wait)
        time.sleep(wait)


def parse_time(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


@dataclass
class FPL:
    bootstrap: dict
    fixtures: list
    _live: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "FPL":
        return cls(get("bootstrap-static/"), get("fixtures/"))

    # ---- lookups --------------------------------------------------------------------------
    @property
    def elements(self) -> list[dict]:
        return self.bootstrap["elements"]

    @property
    def E(self) -> dict[int, dict]:
        return {e["id"]: e for e in self.elements}

    @property
    def T(self) -> dict[int, dict]:
        return {t["id"]: t for t in self.bootstrap["teams"]}

    def short(self, team_id: int) -> str:
        return self.T[team_id]["short_name"]

    def event(self, gw: int) -> dict:
        return next(e for e in self.bootstrap["events"] if e["id"] == gw)

    @property
    def next_event(self) -> dict | None:
        return next((e for e in self.bootstrap["events"] if e.get("is_next")), None)

    @property
    def last_finished(self) -> dict | None:
        done = [e for e in self.bootstrap["events"] if e.get("finished")]
        return done[-1] if done else None

    def gw_fixtures(self, gw: int) -> list[dict]:
        return sorted([f for f in self.fixtures if f["event"] == gw], key=lambda f: f["kickoff_time"] or "")

    def live(self, gw: int) -> dict[int, dict]:
        if gw not in self._live:
            self._live[gw] = {e["id"]: e["stats"] for e in get(f"event/{gw}/live/")["elements"]}
        return self._live[gw]

    def dream_team(self, gw: int) -> dict:
        return get(f"dream-team/{gw}/")


# ---- images ----------------------------------------------------------------------------------
def season_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return datetime(now.year if now.month >= 7 else now.year - 1, 7, 1, tzinfo=timezone.utc)


def _uri(data: bytes, ctype: str = "image/png") -> str:
    return f"data:{ctype};base64," + base64.b64encode(data).decode()


class Images:
    """Badges and photos as embedded images, fetched once per run."""

    def __init__(self, fpl: FPL):
        self.fpl = fpl
        self._badges: dict[int, str] = {}
        self._photos: dict[int, str] = {}
        self.http = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": USER_AGENT})

    def badge(self, team_id: int) -> str:
        if team_id not in self._badges:
            code = self.fpl.T[team_id]["code"]
            uri = ""
            for _ in range(3):
                try:
                    r = self.http.get(BADGE.format(code=code))
                    if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/"):
                        uri = _uri(r.content, r.headers["content-type"].split(";")[0])
                    break
                except httpx.HTTPError:
                    continue
            self._badges[team_id] = uri
        return self._badges[team_id]

    def photo(self, el: dict) -> str:
        """Official FPL photo dated this season, or '' (the post then shows the badge)."""
        if el["id"] in self._photos:
            return self._photos[el["id"]]
        found = ""
        yy = datetime.now(timezone.utc).year % 100
        for y in (yy + 1, yy, yy - 1):
            for size in ("500x500", "250x250", "110x140"):
                try:
                    r = self.http.get(PHOTO.format(yy=y, size=size, code=el["code"]))
                except httpx.HTTPError:
                    continue
                if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/") or len(r.content) < 2000:
                    continue
                try:
                    when = parsedate_to_datetime(r.headers["last-modified"])
                except (KeyError, TypeError, ValueError):
                    when = None
                if when is None or when < season_start():
                    log.info("photo for %s refused: dated %s", el["web_name"], when)
                    continue
                found = _uri(r.content)
                break
            if found:
                break
        self._photos[el["id"]] = found
        return found
