#!/usr/bin/env python3
"""Gather recent reputable public news (BBC, Guardian, Sky) to supplement the Times briefing.
Usage: gather_sources.py <out_dir> [max_articles]
Writes <out_dir>/web_index.md (one entry per article) and <out_dir>/web/<id>.txt (full text, English).
Only public RSS feeds + public article pages; no logins, no keys. Never fails hard: on any error the
index may simply be shorter (the episode can still be built from the Times material alone)."""
import sys, os, re, time, json, datetime as dt, concurrent.futures as cf
import feedparser, requests, trafilatura
OUT = sys.argv[1]; MAX = int(sys.argv[2]) if len(sys.argv) > 2 else 60
FEEDS = [  # (source label, url) - order = priority
 ("BBC News", "https://feeds.bbci.co.uk/news/uk/rss.xml"),
 ("BBC News", "https://feeds.bbci.co.uk/news/politics/rss.xml"),
 ("BBC News", "https://feeds.bbci.co.uk/news/health/rss.xml"),
 ("BBC News", "https://feeds.bbci.co.uk/news/world/rss.xml"),
 ("BBC News", "https://feeds.bbci.co.uk/news/business/rss.xml"),
 ("BBC News", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"),
 ("BBC News", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
 ("《卫报》", "https://www.theguardian.com/uk-news/rss"),
 ("《卫报》", "https://www.theguardian.com/politics/rss"),
 ("《卫报》", "https://www.theguardian.com/society/health/rss"),
 ("《卫报》", "https://www.theguardian.com/society/rss"),
 ("《卫报》", "https://www.theguardian.com/world/rss"),
 ("《卫报》", "https://www.theguardian.com/uk/business/rss"),
 ("《卫报》", "https://www.theguardian.com/uk/money/rss"),
 ("天空新闻", "https://feeds.skynews.com/feeds/rss/uk.xml"),
 ("天空新闻", "https://feeds.skynews.com/feeds/rss/world.xml"),
 ("天空新闻", "https://feeds.skynews.com/feeds/rss/politics.xml"),
]
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}
SKIP = re.compile(r"/(live|video|av|sounds|sport|football|crosswords|quiz|games|newsletters|in-pictures|gallery)/|/live-|business-live", re.I)
now = dt.datetime.now(dt.timezone.utc); horizon = now - dt.timedelta(hours=30)
seen, items = set(), []
for src, url in FEEDS:
    try:
        d = feedparser.parse(requests.get(url, headers=UA, timeout=20).content)
    except Exception as e:
        print(f"feed fail {url}: {e}", file=sys.stderr); continue
    for e in d.entries[:25]:
        link = (e.get("link") or "").split("?")[0].split("#")[0]
        if not link or link in seen or SKIP.search(link): continue
        t = e.get("published_parsed") or e.get("updated_parsed")
        if t and dt.datetime(*t[:6], tzinfo=dt.timezone.utc) < horizon: continue
        title = re.sub(r"\s+", " ", e.get("title", "")).strip()
        key = re.sub(r"\W+", "", title.lower())[:60]
        if key in seen: continue
        seen.update({link, key})
        items.append({"source": src, "url": link, "title": title,
                      "summary": re.sub(r"<[^>]+>|\s+", " ", e.get("summary", "")).strip()[:300],
                      "published": time.strftime("%Y-%m-%d %H:%M UTC", t) if t else ""})
# interleave sources so one outlet doesn't dominate, then cap
by = {}
for it in items: by.setdefault(it["source"], []).append(it)
mixed = []
while any(by.values()):
    for k in list(by):
        if by[k]: mixed.append(by[k].pop(0))
mixed = mixed[: MAX + 20]

def fetch(it):
    try:
        r = requests.get(it["url"], headers=UA, timeout=25); r.raise_for_status()
        if "charset" not in r.headers.get("content-type", "").lower(): r.encoding = "utf-8"
        txt = trafilatura.extract(r.text, include_comments=False, include_tables=False, favor_precision=True) or ""
        txt = re.sub(r"^\s*-?\s*Published\s*", "", txt)
        return it, re.sub(r"\n{3,}", "\n\n", txt).strip()
    except Exception as e:
        return it, ""
os.makedirs(f"{OUT}/web", exist_ok=True)
got = []
with cf.ThreadPoolExecutor(8) as ex:
    for it, txt in ex.map(fetch, mixed):
        if len(txt) >= 800 and len(got) < MAX:
            it["text"] = txt[:12000]; got.append(it)
idx = ["# 网络补充来源（英文原文，公开页面；引用时须注明来源）\n"]
for i, it in enumerate(got, 1):
    it["id"] = f"W{i:02d}"
    open(f"{OUT}/web/{it['id']}.txt", "w", encoding="utf-8").write(
        f"来源：{it['source']}｜{it['title']}｜{it['published']}\n{it['url']}\n\n{it['text']}\n")
    first = re.sub(r"\s+", " ", it["text"])[:280]
    idx.append(f"[{it['id']}] {it['source']}｜{it['published']}｜{it['title']}\n    {first}…\n")
open(f"{OUT}/web_index.md", "w", encoding="utf-8").write("\n".join(idx))
json.dump([{k: v for k, v in it.items() if k != "text"} for it in got], open(f"{OUT}/web_sources.json", "w"), ensure_ascii=False, indent=1)
print(f"gather_sources: {len(got)} articles ({sum(len(i['text']) for i in got)} chars) from {len(items)} feed items")
