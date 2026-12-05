#!/usr/bin/env python3
"""Draw the 3000x3000 podcast artwork used by the RSS feed. Usage: make_square_art.py [out.jpg]
Env: PODCAST_TITLE, PODCAST_SUBTITLE (default "Daily News Podcast"), FONT_BOLD / FONT_REGULAR."""
import math, os, sys
from PIL import Image, ImageDraw, ImageFont
S = 3000
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.environ.get("PODCAST_WORK_DIR", "work"), "podcast_art_3000.jpg")
title = os.environ.get("PODCAST_TITLE", "每日新闻播客")
sub = os.environ.get("PODCAST_SUBTITLE", "Daily News Podcast")
os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
img = Image.new("RGB", (S, S)); d = ImageDraw.Draw(img)
for y in range(S):
    t = y / S; d.line([(0, y), (S, y)], fill=(int(18+10*t), int(32+70*t), int(64+60*t)))
for i in range(40):
    x = 420 + i * 55; h = 80 + 200 * abs(math.sin(i * 0.55)) * (1 - abs(i - 20) / 26)
    d.rounded_rectangle([x, 2050 - h, x + 28, 2050 + h], radius=14, fill=(255, 196, 92))

def find_font(env, candidates):
    for p in [os.environ.get(env, "")] + candidates:
        if p and os.path.exists(p):
            return p
    sys.exit(f"No CJK font found; set {env} to a font file path (e.g. Noto Sans CJK).")

bold = find_font("FONT_BOLD", ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"])
reg = find_font("FONT_REGULAR", ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", bold])
def load(p, size):
    return ImageFont.truetype(p, size, index=2) if p.endswith(".ttc") else ImageFont.truetype(p, size)
half = (len(title) + 1) // 2
lines = [title[:half], title[half:]] if len(title) > 4 else [title]
size = min(400, int(2400 / max(len(l) for l in lines)))
f1, f2 = load(bold, size), load(reg, 150)
def c(t, f, y, fill): d.text(((S - d.textlength(t, font=f)) / 2, y), t, font=f, fill=fill)
y = 520
for l in lines:
    c(l, f1, y, (255, 255, 255)); y += int(size * 1.15)
c(sub, f2, max(y + 40, 1500), (220, 235, 245))
img.save(out, quality=88)
