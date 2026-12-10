"""Profile-picture options for Fantasy Guru, plus a preview of how each looks as Instagram's round avatar.

Run:  python profile.py profile_options
"""
from __future__ import annotations

import sys
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
TEMPLATES = HERE / "src" / "fantasyguru" / "templates"
from fantasyguru.render import render_pages  # noqa: E402

OPTIONS = {"headband": "8_headband_hero", "band_zoom": "11_headband_zoom", "band_zoom_blue": "12_headband_zoom_blue"}


def circle(img: Image.Image, size: int) -> Image.Image:
    im = img.resize((size, size), Image.LANCZOS)
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask.resize((size, size), Image.LANCZOS))
    return out


def main(out: Path) -> None:
    env = Environment(loader=FileSystemLoader(TEMPLATES))
    pages = [env.get_template("profile.html.j2").render(v=v) for v in OPTIONS]
    paths = render_pages(pages, out, "profile", size=(1080, 1080))
    finals = []
    for path, name in zip(paths, OPTIONS.values()):
        final = out / f"{name}.jpg"
        path.replace(final)
        finals.append(final)
        print(final)
    # preview: each option as a big circle and at real Instagram size (110 px)
    sheet = Image.new("RGB", (len(finals) * 360 + 40, 560), "#ffffff")
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arialbd.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    for i, f in enumerate(finals):
        img = Image.open(f).convert("RGB")
        x = 40 + i * 360
        big = circle(img, 300)
        sheet.paste(big, (x, 30), big)
        small = circle(img, 110)
        sheet.paste(small, (x + 95, 360), small)
        d.text((x, 500), f.stem.replace("_", " "), fill="#111", font=font)
    sheet.save(out / "preview_round.jpg", quality=92)
    print(out / "preview_round.jpg")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
