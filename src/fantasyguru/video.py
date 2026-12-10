"""Reels: an HTML scene with a `seek(t)` function -> frames captured in headless Chromium -> mp4 with ffmpeg.

The scene draws itself for any second t, so the video is the same on every machine. Sound is synthesised
(no music licences needed). 1080x1920 at 30 fps.
"""
from __future__ import annotations

import logging
import os
import subprocess
import wave
from pathlib import Path

log = logging.getLogger("fantasyguru")
W, H, FPS, SR = 1080, 1920, 30, 48000


def quiz_timeline(secs: int = 7) -> dict:
    count = 2.5
    return {"top": 0.1, "question": 0.45, "options": [1.2, 1.5, 1.8], "count": count, "secs": secs,
            "reveal": count + secs + 0.35, "dur": count + secs + 0.35 + 4.6, "cover": 2.3}


def quiz_sound(tl: dict, path: Path) -> Path:
    import numpy as np

    n = int(SR * tl["dur"])
    track = np.zeros(n, np.float32)
    rng = np.random.default_rng(7)

    def add(a, t):
        i = int(t * SR); j = min(n, i + len(a))
        if 0 <= i < n:
            track[i:j] += a[: j - i]

    def tone(freq, dur, vol=0.5, decay=28, square=False):
        tt = np.linspace(0, dur, int(SR * dur), False)
        w = np.sign(np.sin(2 * np.pi * freq * tt)) if square else np.sin(2 * np.pi * freq * tt)
        return (w * np.exp(-decay * tt) * vol).astype(np.float32)

    def crowd(dur=2.6, vol=0.30):
        m = int(SR * dur)
        nz = np.convolve(rng.standard_normal(m).astype(np.float32), np.ones(380) / 380, mode="same")
        env = np.minimum(np.linspace(0, 1, m) * 3, 1) * np.exp(-1.4 * np.linspace(0, dur, m))
        return (nz * env * vol).astype(np.float32)

    add(np.concatenate([tone(523, 0.09, 0.4, 14), tone(784, 0.14, 0.45, 10)]), tl["top"])
    add(tone(330, 0.16, 0.5, 16), tl["question"])
    for i, t in enumerate(tl["options"]):
        add(tone(620 + 90 * i, 0.09, 0.45, 26), t)
    for k in range(tl["secs"]):                                   # one tick a second, higher for the last three
        last = tl["secs"] - k <= 3
        add(tone(1400 if last else 1050, 0.06, 0.55 if last else 0.45, 50), tl["count"] + k)
    add(tone(190, 0.38, 0.55, 4, square=True) + tone(240, 0.38, 0.45, 4), tl["count"] + tl["secs"])
    add(np.concatenate([tone(784, 0.10, 0.5, 10), tone(1047, 0.10, 0.5, 9), tone(1568, 0.6, 0.55, 5)]), tl["reveal"])
    add(crowd(), tl["reveal"] + 0.05)
    add(tone(880, 0.12, 0.35, 18), tl["reveal"] + 0.5)
    pcm = (np.clip(track, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SR); wf.writeframes(pcm.tobytes())
    return path


def render_reel(doc: str, tl: dict, out: Path, sound=quiz_sound) -> tuple[Path, Path]:
    """Writes out (mp4) and its cover (jpg, the frame at tl['cover']). Returns both paths."""
    import imageio_ffmpeg
    from playwright.sync_api import sync_playwright

    out.parent.mkdir(parents=True, exist_ok=True)
    wav = sound(tl, out.with_suffix(".wav"))
    cover = out.with_name(out.stem + "-cover.jpg")
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "pipe:0", "-i", str(wav),
           "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "19", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-shortest", "-movflags", "+faststart", str(out)]
    frames = int(FPS * tl["dur"])
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel=os.environ.get("FG_BROWSER_CHANNEL") or None)
            page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            try:
                page.set_content(doc, wait_until="networkidle", timeout=20_000)
            except Exception:
                page.set_content(doc, wait_until="load")
            page.evaluate("document.fonts.ready.then(() => window.fit && window.fit())")
            page.evaluate(f"document.body.classList.add('cover'); seek({tl['cover']})")     # laid out for the profile grid
            page.screenshot(path=str(cover), type="jpeg", quality=92)
            page.evaluate("document.body.classList.remove('cover')")
            for i in range(frames):
                page.evaluate(f"seek({i / FPS:.4f})")
                proc.stdin.write(page.screenshot(type="jpeg", quality=92))
            browser.close()
    finally:
        proc.stdin.close()
        rc = proc.wait()
        wav.unlink(missing_ok=True)
    if rc != 0:
        raise RuntimeError(f"ffmpeg failed ({rc})")
    log.info("reel: %d frames, %.1fs, %.1f MB", frames, tl["dur"], out.stat().st_size / 1e6)
    return out, cover
