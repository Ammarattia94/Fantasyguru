"""HTML templates -> JPEGs (1080x1350, Instagram 4:5) with headless Chromium."""
from __future__ import annotations

import io
import logging
import os
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

TEMPLATES = Path(__file__).parent / "templates"
env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html", "j2"]))


def html(template: str, **ctx) -> str:
    return env.get_template(template).render(**ctx)


def render_pages(pages: list[str], out_dir: Path, prefix: str, size: tuple[int, int] = (1080, 1350)) -> list[Path]:
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("FG_BROWSER_CHANNEL") or None)
        page = browser.new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=1)
        for n, doc in enumerate(pages, start=1):
            try:
                page.set_content(doc, wait_until="networkidle", timeout=20_000)
            except Exception:
                page.set_content(doc, wait_until="load")
            page.evaluate("document.fonts.ready.then(() => window.fitText && window.fitText())")
            over = page.evaluate("(() => { const f = document.querySelector('.frame'); return f ? f.scrollHeight - f.clientHeight : 0; })()")
            if over > 0:
                logging.getLogger("fantasyguru").warning("%s page %d: content is %dpx too tall for the image", prefix, n, over)
            png = page.screenshot(type="png", full_page=False)
            path = out_dir / f"{prefix}-{n}.jpg"
            Image.open(io.BytesIO(png)).convert("RGB").save(path, "JPEG", quality=92, optimize=True)
            paths.append(path)
        browser.close()
    return paths
