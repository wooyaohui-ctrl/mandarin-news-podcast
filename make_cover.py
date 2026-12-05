#!/usr/bin/env python3
"""Draw a 1280x720 dated cover. Usage: make_cover.py "<date text>" <out.png>
Env: PODCAST_TITLE (title text), FONT_BOLD / FONT_REGULAR (path to a CJK-capable font; .ttc index 2 = Simplified Chinese
in Noto Sans CJK)."""
import math, os, sys
from PIL import Image, ImageDraw, ImageFont
date, out = sys.argv[1], sys.argv[2]
title = os.environ.get("PODCAST_TITLE", "每日新闻播客")
W, H = 1280, 720
img = Image.new("RGB", (W, H))
d = ImageDraw.Draw(img)
for y in range(H):  # vertical gradient navy -> teal
    t = y / H
    d.line([(0, y), (W, y)], fill=(int(18+10*t), int(32+70*t), int(64+60*t)))
for i in range(48):  # simple sound-wave motif (original artwork)
    x = 140 + i * 21
    h = 30 + 50 * abs(math.sin(i * 0.55)) * (1 - abs(i - 24) / 30)
    d.rounded_rectangle([x, 560 - h, x + 10, 560 + h], radius=5, fill=(255, 196, 92))

def find_font(env, candidates):
    for p in [os.environ.get(env, "")] + candidates:
        if p and os.path.exists(p):
            return p
    sys.exit(f"No CJK font found; set {env} to a font file path (e.g. Noto Sans CJK).")

bold = find_font("FONT_BOLD", ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"])
reg = find_font("FONT_REGULAR", ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", bold])
def load(p, size):
    return ImageFont.truetype(p, size, index=2) if p.endswith(".ttc") else ImageFont.truetype(p, size)
f1 = load(bold, min(110, int(1100 / max(len(title), 1))))
f2 = load(reg, 56)
def center(text, font, y, fill):
    w = d.textlength(text, font=font)
    d.text(((W - w) / 2, y), text, font=font, fill=fill)
center(title, f1, 150, (255, 255, 255))
center(date, f2, 310, (220, 235, 245))
img.save(out)
