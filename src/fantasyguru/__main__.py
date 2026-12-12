"""Fantasy Guru command line.

  check        is anything due? (writes run/kind to $GITHUB_OUTPUT)
  build        build the first due post: images in site/<run>/, details in out/manifest.json
  publish      post the built images to Instagram and remember the post
  check-token  confirm the Instagram token works
  samples DIR  render every post type from current FPL data, for a preview (nothing is posted)
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import notify, state as st
from .config import ROOT, load_config

log = logging.getLogger("fantasyguru")
OUT = ROOT / "out"
SITE = ROOT / "site"


def output(**kv) -> None:
    """Step outputs for GitHub Actions (and a copy on the console)."""
    path = os.environ.get("GITHUB_OUTPUT")
    lines = [f"{k}={str(v).lower() if isinstance(v, bool) else v}" for k, v in kv.items()]
    print("\n".join(lines))
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")


def stamp(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def has_instagram() -> bool:
    return bool(os.environ.get("IG_USER_ID") and os.environ.get("IG_ACCESS_TOKEN"))


def cmd_check(args) -> int:
    import httpx

    from .data import FPL
    from .schedule import due

    if not args.dry_run and not has_instagram():
        print("::notice::Instagram secrets (IG_USER_ID, IG_ACCESS_TOKEN) are not set yet: nothing will be posted.")
        output(run=False, kind="")
        return 0
    cfg, state = load_config(), st.load()
    try:
        fpl = FPL.load()
    except httpx.HTTPError as exc:                  # FPL still refusing after the retries: the next check (3 minutes) tries again
        print(f"::notice::FPL is not answering ({exc}); the next check will try again.")
        output(run=False, kind="")
        return 0
    items = due(cfg, state, fpl)
    if args.kind:
        items = [it for it in items if it[0] == args.kind] or [(args.kind, f"{args.kind}:manual:{stamp()}", {})]
    for kind, key, _ in items:
        print(f"due: {kind}  ({key})")
    output(run=bool(items), kind=items[0][0] if items else "")
    return 0


def _make(builder, kind: str, key: str, args: dict):
    builder.pick_theme(key)
    method = getattr(builder, kind)
    return method(key, **args)


def _manual_args(kind: str, fpl) -> dict:
    """Arguments for a post asked for by hand (workflow_dispatch / samples): the latest finished data."""
    if kind in ("review", "team_of_week", "due_a_haul", "flops", "club_points"):
        last = fpl.last_finished
        return {"gw": last["id"]} if last else {}
    if kind == "roundup":
        done = [f["kickoff_time"] for f in fpl.fixtures if f.get("kickoff_time") and (f.get("finished") or f.get("finished_provisional"))]
        return {"kickoff": max(done)} if done else {}
    return {}


def cmd_build(args) -> int:
    from .data import FPL
    from .posts import Builder, Post
    from .render import render_pages
    from .schedule import due

    cfg, state = load_config(), st.load()
    fpl = FPL.load()
    now = datetime.now(timezone.utc)
    items = due(cfg, state, fpl, now)
    if args.kind:
        items = [it for it in items if it[0] == args.kind] or [(args.kind, f"{args.kind}:manual:{stamp(now)}", _manual_args(args.kind, fpl))]
    builder = Builder(cfg, state, fpl, now)
    changed = False
    for kind, key, kw in items:
        try:
            result = _make(builder, kind, key, kw)
        except Exception as exc:  # one broken post type must not block the others
            log.exception("building %s failed", key)
            notify.send(f"⚠️ Fantasy Guru: building {key} failed: {exc}")
            continue
        if not isinstance(result, Post):
            print(f"skip {key}: {result.reason}")
            st.apply(state, {**result.state_update, "done": {key: stamp(now)}})
            builder.state = state
            changed = True
            continue
        run = args.run_id or now.strftime("%Y%m%d%H%M%S")
        video = None
        if result.reel:                      # a Reel: one mp4 and its cover, no Story
            from .video import render_reel
            video, cover = render_reel(result.pages[0], result.reel["timeline"], SITE / run / f"{kind}.mp4")
            paths, story = [cover], None
        else:
            paths = render_pages(result.pages, SITE / run, kind)
            story = render_story(paths[0], result.summary, builder, SITE / run, kind) if cfg.get("instagram", {}).get("stories") else None
        OUT.mkdir(parents=True, exist_ok=True)
        manifest = {"kind": kind, "key": key, "theme": f"{result.reel.get('look', '')} reel".strip() if video else builder.theme, "caption": result.caption, "summary": result.summary,
                    "images": [p.relative_to(SITE).as_posix() for p in paths], "video": video.relative_to(SITE).as_posix() if video else "",
                    "story": story.relative_to(SITE).as_posix() if story else "", "state_update": result.state_update}
        (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
        (SITE / "index.html").write_text("<!doctype html><title>Fantasy Guru</title>", encoding="utf-8")
        print(f"built {key} [{manifest['theme']}]: {result.summary} ({'a reel' if video else str(len(paths)) + ' image' + 's' * (len(paths) > 1)})")
        if changed:
            st.save(state)
        output(skip=False, kind=kind, state_changed=changed)
        return 0
    if changed:
        st.save(state)
    output(skip=True, kind="", state_changed=changed)
    return 0


def render_story(first: Path, title: str, builder, out_dir: Path, prefix: str) -> Path:
    """A 1080x1920 Story showing the post's first image as a card (an image posted straight to a Story gets cropped)."""
    import base64
    from .render import html, render_pages
    image = "data:image/jpeg;base64," + base64.b64encode(first.read_bytes()).decode()
    page = html("story.html.j2", image=image, title=title, handle=builder.brand["handle"], theme=builder.theme)
    return render_pages([page], out_dir, f"{prefix}-story", size=(1080, 1920))[0]


def cmd_publish(args) -> int:
    from .instagram import Instagram

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    base = args.base_url.rstrip("/")
    urls = [f"{base}/{rel}" for rel in manifest["images"]]
    ig = Instagram(os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"], os.environ.get("IG_API_VERSION", ""))
    try:
        if manifest.get("video"):
            media = ig.post_reel(f"{base}/{manifest['video']}", manifest["caption"], cover_url=urls[0])
        else:
            media = ig.post_image(urls[0], manifest["caption"]) if len(urls) == 1 else ig.post_carousel(urls, manifest["caption"])
    except Exception as exc:
        notify.send(f"❌ Fantasy Guru: posting {manifest['summary']} failed: {exc}")
        raise
    link = ig.permalink(media)
    if manifest.get("story"):
        try:  # the post is already out: a failed Story must not make the run fail and repeat the post
            ig.post_story(f"{base}/{manifest['story']}")
        except Exception as exc:
            log.warning("story failed: %s", exc)
            notify.send(f"⚠️ Fantasy Guru: the post is out but the Story failed: {exc}")
    state = st.load()
    done = {manifest["key"]: stamp()}
    if ":manual:" in manifest["key"]:     # started by hand: it still counts as today's post of that kind, so the schedule does not repeat it
        from zoneinfo import ZoneInfo
        cfg = load_config()
        sch = cfg["schedule"]
        if manifest["kind"] in {"price_changes", "buy_sell", "price_watch", "injuries", *(sch.get("daily") or {}), *(sch.get("weekly") or {})}:
            done[f"{manifest['kind']}:{datetime.now(ZoneInfo(cfg['display']['timezone'])).date().isoformat()}"] = stamp()
        if manifest["kind"] in (sch.get("gameweek") or {}):  # a once-per-gameweek post: this gameweek's one is done
            try:
                from .data import FPL
                done[f"{manifest['kind']}:{FPL.load().next_event['id']}"] = stamp()
            except Exception as exc:
                log.warning("could not mark the gameweek post as done: %s", exc)
    st.apply(state, {**manifest.get("state_update", {}), "done": done})
    # a short history of real posts (skipped ones are only in "done"), for the dashboard
    state["posts"] = (state.get("posts") or [])[-199:] + [{"kind": manifest["kind"], "summary": manifest["summary"], "theme": manifest.get("theme", ""),
                                                           "media_id": media, "permalink": link or "", "at": stamp()}]
    st.save(state)
    print(f"posted {manifest['summary']}: {link or media}")
    notify.send(f"✅ Fantasy Guru posted: {manifest['summary']}\n{link}")
    return 0


def cmd_stats(args) -> int:
    """Likes and comments of the last two weeks' posts -> state/stats.json (read by the dashboard)."""
    from .config import STATE_PATH
    from .instagram import Instagram

    if not has_instagram():
        print("::notice::Instagram secrets are not set yet.")
        return 0
    ig = Instagram(os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"], os.environ.get("IG_API_VERSION", ""))
    path = STATE_PATH.with_name("stats.json")
    try:
        old = json.loads(path.read_text(encoding="utf-8")).get("posts", {})
    except (FileNotFoundError, ValueError):
        old = {}
    now = datetime.now(timezone.utc)
    posts, failed = {}, 0
    for p in st.load().get("posts") or []:
        mid = str(p.get("media_id") or "")
        if not mid or now - datetime.fromisoformat(p["at"].replace("Z", "+00:00")) > timedelta(days=14):
            continue
        row = {"kind": p["kind"], "at": p["at"], "theme": p.get("theme", ""), "summary": p.get("summary", "")}
        try:
            row.update(ig.media_stats(mid))
        except Exception as exc:                    # a deleted post, or Instagram is busy: keep the last numbers we had
            failed += 1
            log.warning("stats for %s (%s) failed: %s", p["kind"], mid, exc)
            if mid not in old:
                continue
            row = {**old[mid], "gone": True}
        posts[mid] = row
    path.write_text(json.dumps({"updated": stamp(now), "posts": posts}, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    print(f"stats for {len(posts)} posts ({failed} could not be read)")
    return 0


def cmd_check_token(args) -> int:
    from .instagram import Instagram

    if not has_instagram():
        print("::notice::Instagram secrets are not set yet.")
        return 0
    me = Instagram(os.environ["IG_USER_ID"], os.environ["IG_ACCESS_TOKEN"], os.environ.get("IG_API_VERSION", "")).check()
    print(f"token OK for @{me.get('username')}")
    return 0


def cmd_samples(args) -> int:
    """Every post type from today's FPL data, ignoring the schedule and what was already posted."""
    from .data import FPL
    from .posts import Builder, Post, TEMPLATE
    from .render import render_pages

    cfg, fpl = load_config(), FPL.load()
    if args.theme:
        cfg["theme"], cfg["looks"] = args.theme, {}
    now = datetime.now(timezone.utc)
    state = st.load()
    # previews need "yesterday": prices before this gameweek's changes, and a week of injury news
    state["prices"] = {str(e["id"]): e["now_cost"] - (e.get("cost_change_event") or 0) for e in fpl.elements}
    state["injuries_seen"] = stamp(now - timedelta(days=7))
    state["recent_calls"] = []
    cfg.setdefault("schedule", {})["press_hours"] = 24 * 10     # previews: a week of team news, not only today's
    builder = Builder(cfg, state, fpl, now)
    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    kinds = args.only or list(TEMPLATE)
    captions = []
    for n, kind in enumerate(kinds, start=1):
        kw = _manual_args(kind, fpl)
        try:
            result = _make(builder, kind, f"{kind}:sample", kw)
        except Exception as exc:
            log.exception("sample %s failed", kind)
            print(f"FAILED {kind}: {exc}")
            continue
        if not isinstance(result, Post):
            print(f"skip {kind}: {result.reason}")
            continue
        if result.reel:
            from .video import render_reel
            render_reel(result.pages[0], result.reel["timeline"], out / f"{n:02d}_{kind}.mp4")
        else:
            paths = render_pages(result.pages, out, f"{n:02d}_{kind}")
            render_story(paths[0], result.summary, builder, out, f"{n:02d}_{kind}")
        captions.append(f"===== {kind} [{builder.theme}] =====\n{result.caption}\n")
        print(f"ok {kind} [{builder.theme}]: {result.summary}")
    (out / "captions.txt").write_text("\n".join(captions), encoding="utf-8")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="fantasyguru")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--kind", default="", help="ask for one post type by hand")
    c.add_argument("--dry-run", action="store_true")
    b = sub.add_parser("build")
    b.add_argument("--kind", default="")
    b.add_argument("--run-id", default="")
    pub = sub.add_parser("publish")
    pub.add_argument("--manifest", default=str(OUT / "manifest.json"))
    pub.add_argument("--base-url", required=True)
    sub.add_parser("check-token")
    sub.add_parser("stats")
    s = sub.add_parser("samples")
    s.add_argument("dir")
    s.add_argument("--only", nargs="*")
    s.add_argument("--theme", default="", help="force one look (comic, guru, clean) instead of config.yaml")
    args = p.parse_args(argv)
    return {"check": cmd_check, "build": cmd_build, "publish": cmd_publish,
            "check-token": cmd_check_token, "stats": cmd_stats, "samples": cmd_samples}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
