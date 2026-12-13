"""Offline tests for scripts/publish_guard.py: the bot's real publish code runs against a pretend Instagram.

Nothing here reaches the internet: every request the bot makes is answered by `Instagram` below.
Run:  python -m pytest -q scripts
"""
from __future__ import annotations

import json

import httpx
import pytest

import publish_guard as guard

CAPTION = "Captain picks for GW15 🧢\n#FPL"


class Instagram:
    """A pretend Graph API. `fail` names the call that goes wrong and how."""

    def __init__(self, fail: dict | None = None):
        self.fail = fail or {}
        self.calls: list[str] = []
        self.n = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rsplit("/", 1)[-1]
        form = dict(httpx.QueryParams(request.content.decode())) if request.method == "POST" else {}
        if request.method == "POST" and path == "media":
            name = "create_story" if form.get("media_type") == "STORIES" else "create"
        elif request.method == "POST" and path == "media_publish":
            name = "publish_story" if form["creation_id"].startswith("story") else "publish"
        elif "permalink" in str(request.url):
            name = "permalink"
        else:
            name = "status"
        self.calls.append(name)
        how = self.fail.get(name)
        if how == "timeout":
            raise httpx.ReadTimeout("The read operation timed out", request=request)
        if how == "status_error":
            return httpx.Response(200, json={"status_code": "ERROR"})
        if isinstance(how, tuple):
            return httpx.Response(how[0], json={"error": {"message": how[2], "code": how[1]}})
        if name in ("create", "create_story"):
            self.n += 1
            return httpx.Response(200, json={"id": f"{'story' if name == 'create_story' else 'box'}{self.n}"})
        if name == "status":
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if name in ("publish", "publish_story"):
            return httpx.Response(200, json={"id": "media77" if name == "publish" else "media88"})
        return httpx.Response(200, json={"permalink": "https://www.instagram.com/p/abc/"})


@pytest.fixture
def publish(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("agency_gate.approve", lambda channel,caption,sources: caption)
    """Runs the guard (and with it the bot's publish command). Returns (exit code, verdict, state, pretend Instagram)."""
    from fantasyguru import state as st

    state_path, manifest_path, outputs = tmp_path / "posted.json", tmp_path / "manifest.json", tmp_path / "outputs.txt"
    state_path.write_text(json.dumps({"done": {"review:14": "2026-12-10T11:41:58Z"}, "prices": {}, "injuries_seen": "", "posts": []}), encoding="utf-8")
    load, save = st.load, st.save
    monkeypatch.setattr(st, "load", lambda path=state_path: load(path))
    monkeypatch.setattr(st, "save", lambda state, path=state_path: save(state, path))
    monkeypatch.setattr(httpx.Client, "request", httpx.Client.request)   # put back after the guard has wrapped it
    monkeypatch.setenv("IG_USER_ID", "1784")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "EAAtest")
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "IG_API_VERSION"):
        monkeypatch.delenv(name, raising=False)

    def go(fail: dict | None = None, story: bool = False, images: int = 1):
        instagram = Instagram(fail)
        init = httpx.Client.__init__
        monkeypatch.setattr(httpx.Client, "__init__", lambda self, *a, **k: init(self, *a, **{**k, "transport": httpx.MockTransport(instagram)}))
        manifest_path.write_text(json.dumps({
            "kind": "captain", "key": "captain:15", "theme": "comic", "caption": CAPTION, "summary": "Captain picks",
            "images": [f"99/captain-{i}.jpg" for i in range(images)], "story": "99/captain-story.jpg" if story else "",
            "state_update": {"recent_calls": [7, 8]}}), encoding="utf-8")
        code = guard.main(["--manifest", str(manifest_path), "--base-url", "https://example.github.io/fantasyguru/"])
        verdict = outputs.read_text(encoding="utf-8").strip().splitlines()[-1].removeprefix("verdict=")
        return code, verdict, json.loads(state_path.read_text(encoding="utf-8")), instagram

    return go


def test_a_normal_post_is_left_to_the_bot(publish):
    code, verdict, state, ig = publish()
    assert (code, verdict) == (0, "ok")
    assert "captain:15" in state["done"] and state["posts"][-1]["media_id"] == "media77" and state["recent_calls"] == [7, 8]
    assert ig.calls == ["create", "status", "publish", "permalink"]


def test_a_carousel_with_a_story_is_left_to_the_bot(publish):
    code, verdict, state, ig = publish(story=True, images=3)
    assert (code, verdict) == (0, "ok") and ig.calls.count("publish") == 1 and ig.calls.count("publish_story") == 1
    assert len(state["posts"]) == 1


def test_expired_token_at_the_first_call_is_safe_to_retry(publish):
    code, verdict, state, ig = publish({"create": (400, 190, "Error validating access token: Session has expired")})
    assert code != 0 and verdict == "safe"
    assert "captain:15" not in state["done"] and state["posts"] == [] and "publish" not in ig.calls


def test_media_that_instagram_cannot_process_is_safe_to_retry(publish):
    code, verdict, state, ig = publish({"status": "status_error"})
    assert code != 0 and verdict == "safe" and "captain:15" not in state["done"] and "publish" not in ig.calls


def test_a_timeout_before_the_publish_call_is_safe_to_retry(publish):
    code, verdict, state, _ = publish({"create": "timeout"})
    assert code != 0 and verdict == "safe" and "captain:15" not in state["done"]


def test_a_timeout_on_the_publish_call_is_recorded_and_never_retried(publish):
    code, verdict, state, _ = publish({"publish": "timeout"})
    assert code != 0 and verdict == "maybe"
    assert "captain:15" in state["done"] and state["recent_calls"] == [7, 8]   # the schedule will not build it again
    assert state["posts"][-1]["unconfirmed"] is True and state["posts"][-1]["summary"].endswith("(not confirmed on Instagram)")


def test_a_server_error_on_the_publish_call_is_recorded_and_never_retried(publish):
    code, verdict, state, _ = publish({"publish": (500, 2, "An unexpected error has occurred. Please retry your request later.")})
    assert code != 0 and verdict == "maybe" and "captain:15" in state["done"]


def test_publish_refused_because_the_media_is_not_ready_is_safe_to_retry(publish):
    code, verdict, state, _ = publish({"publish": (400, 9007, "Media ID is not available")})
    assert code != 0 and verdict == "safe" and "captain:15" not in state["done"]


def test_a_crash_after_the_post_went_out_is_recorded_as_posted(publish):
    code, verdict, state, ig = publish({"permalink": "timeout"})
    assert code != 0 and verdict == "posted"
    assert "captain:15" in state["done"] and state["posts"][-1]["media_id"] == "media77" and "unconfirmed" not in state["posts"][-1]
    assert ig.calls.count("publish") == 1


def test_a_failed_story_does_not_count_as_a_failed_post(publish):
    code, verdict, state, _ = publish({"publish_story": "timeout"}, story=True)
    assert (code, verdict) == (0, "ok") and len(state["posts"]) == 1


def test_a_missing_manifest_is_safe(tmp_path, monkeypatch):
    monkeypatch.setattr(httpx.Client, "request", httpx.Client.request)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "o.txt"))
    assert guard.main(["--manifest", str(tmp_path / "nope.json"), "--base-url", "https://x/"]) != 0
    assert (tmp_path / "o.txt").read_text().strip() == "verdict=safe"


def test_tracker_tells_posts_apart_by_caption():
    t = guard.Tracker()
    for cid, caption, kind in (("1", "first", ""), ("2", "second", ""), ("3", None, "STORIES")):
        t.after(t.before("POST", "https://graph.facebook.com/1784/media", {"data": {"caption": caption, "media_type": kind}}),
                httpx.Response(200, json={"id": cid}))
    t.after(t.before("POST", "https://graph.facebook.com/1784/media_publish", {"data": {"creation_id": "1"}}), httpx.Response(200, json={"id": "m1"}))
    assert t.before("POST", "https://graph.facebook.com/1784/media_publish", {"data": {"creation_id": "3"}}) is None  # the Story
    t.before("POST", "https://graph.facebook.com/1784/media_publish", {"data": {"creation_id": "2"}})                  # no answer
    assert t.outcome("first") == ("published", "m1") and t.outcome("second") == ("asked", "") and t.outcome("third") == ("none", "")
