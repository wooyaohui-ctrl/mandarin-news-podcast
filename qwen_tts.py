#!/usr/bin/env python3
"""Qwen-Audio TTS (QwenCloud / Model Studio non-real-time HTTP API).
Usage: qwen_tts.py <text_file> <out.mp3>
Env:
  QWEN_TTS_API_KEY      required (never printed or logged)
  QWEN_TTS_MODEL        default qwen-audio-3.0-tts-plus
  QWEN_TTS_VOICE        default longanlufeng (龙安路峰, a male news-style system voice)
  QWEN_TTS_BASE         API base URL; default is the Qwen Token Plan endpoint below (the only one this was tested against).
                        On 401/403/Arrearage the other regions in FALLBACK_BASES are tried before failing
  QWEN_TTS_RATE         default 1.05
  QWEN_TTS_INSTRUCTION  default: news-anchor style instruction
  QWEN_TTS_CHUNK        max chars per request (API limit 20000; default 1500 for robustness)
  QWEN_TTS_WORKERS      parallel requests (default 4; documented limit 180 RPM)
  QWEN_TTS_CACHE        optional dir: finished chunks are cached by text hash, so a re-run never re-bills them
A line containing only '§§§' marks a segment boundary: forced chunk break + longer pause (1.2 s).
Policy: any chunk failing after retries -> whole run exits non-zero (caller falls back to edge-tts for the
WHOLE episode, so one episode never mixes two voices). Cached chunks survive for a later retry.
Exit code != 0 on any failure, so the caller can fall back to edge-tts.
"""
import os, sys, re, subprocess, tempfile, time, requests
KEY = os.environ.get("QWEN_TTS_API_KEY", "")
MODEL = os.environ.get("QWEN_TTS_MODEL", "qwen-audio-3.0-tts-plus")
VOICE = os.environ.get("QWEN_TTS_VOICE", "longanlufeng")
BASE = os.environ.get("QWEN_TTS_BASE", "https://token-plan.maas.qianwenaiapi.com").rstrip("/")
# Regions that offer Qwen-Audio-TTS; tried in order (configured base first) when a region rejects the key/model.
FALLBACK_BASES = [BASE] + [b for b in ["https://token-plan.maas.qianwenaiapi.com", "https://token-plan.cn-beijing.maas.aliyuncs.com", "https://cn-beijing.maas.qwencloudapi.com", "https://ap-southeast-1.maas.qwencloudapi.com", "https://dashscope.aliyuncs.com", "https://dashscope-intl.aliyuncs.com"] if b != BASE]
REGION_ERRORS = {"InvalidApiKey", "AccessDenied.Unpurchased", "AccessDenied", "Arrearage", "Model.AccessDenied"}
RATE = float(os.environ.get("QWEN_TTS_RATE", "1.05"))
INSTR = os.environ.get("QWEN_TTS_INSTRUCTION", "请用标准普通话，以沉稳、清晰、自然的新闻主播语气播报，语速适中。")
CHUNK = int(os.environ.get("QWEN_TTS_CHUNK", "1500"))
PATH = "/api/v1/services/audio/tts/SpeechSynthesizer"
POST_TMO = int(os.environ.get("QWEN_TTS_REQ_TIMEOUT", "240"))   # a 1500-char chunk normally takes ~80 s

class RegionReject(Exception): pass

def scrub(s): return str(s).replace(KEY, "***") if KEY else str(s)

def chunks_with_breaks(text):
    """[(chunk, is_segment_end)] - '§§§' lines force a chunk break."""
    res = []
    segs = [g for g in re.split(r"(?m)^\s*§§§\s*$", text) if g.strip()]
    for si, g in enumerate(segs):
        cs = chunks(g)
        for ci, c in enumerate(cs):
            res.append((c, ci == len(cs) - 1 and si < len(segs) - 1))
    return res

def chunks(text, n=CHUNK):
    out, cur = [], ""
    for p in [p.strip() for p in text.splitlines() if p.strip()]:
        for s in re.findall(r'[^。！？!?；;]+[。！？!?；;”"」』]*|.+$', p):
            while len(s) > n:
                cut = max(s.rfind(c, 0, n) for c in "，,、：:")
                cut = cut + 1 if cut > 0 else n
                if cur: out.append(cur); cur = ""
                out.append(s[:cut]); s = s[cut:]
            if cur and len(cur) + len(s) + 1 > n:
                out.append(cur); cur = s
            else:
                cur += s
        cur += "\n"          # keep paragraph breaks (natural pauses)
    if cur.strip(): out.append(cur)
    return [c.strip() for c in out if c.strip()]

def synth(text, out_path, base, tries=int(os.environ.get('QWEN_TTS_TRIES', '4'))):
    last = None
    body = {"model": MODEL, "input": {"text": text, "voice": VOICE, "format": "mp3", "sample_rate": 44100,
            "rate": RATE, "language_hints": ["zh"]}}
    if INSTR: body["input"]["instruction"] = INSTR
    for t in range(tries):
        try:
            r = requests.post(base + PATH, headers={"Authorization": "Bearer " + KEY}, json=body, timeout=(20, POST_TMO))
            code = ""
            try: code = r.json().get("code", "")
            except Exception: pass
            if r.status_code == 429 or "Throttl" in code:
                raise RuntimeError(f"throttled HTTP {r.status_code} {code}")
            if r.status_code in (401, 403) or code in REGION_ERRORS:
                raise RegionReject(f"{base} HTTP {r.status_code} {code}")
            if r.status_code in (400, 404):   # not retryable
                raise SystemExit(f"Qwen TTS HTTP {r.status_code}: {scrub(r.text)[:300]}")
            r.raise_for_status()
            j = r.json()
            url = j["output"]["audio"]["url"].replace("http://", "https://", 1)  # http OSS links return 500
            # download separately with its own retries, so a flaky OSS link never triggers re-synthesis (= re-billing)
            for d in range(4):
                try:
                    a = requests.get(url, timeout=(20, 120)); a.raise_for_status()
                    if len(a.content) < 1000: raise RuntimeError("empty audio")
                    break
                except Exception as e:
                    print(f"qwen download retry {d+1}: {scrub(e)[:160]}", file=sys.stderr)
                    if d == 3: raise
                    time.sleep(5 * (d + 1))
            open(out_path, "wb").write(a.content)
            return j.get("usage")
        except (SystemExit, RegionReject): raise
        except Exception as e:
            last = e; print(f"qwen retry {t+1}: {scrub(e)[:200]}", file=sys.stderr); time.sleep(10 * (t + 1))
    raise SystemExit(f"Qwen TTS failed: {scrub(last)[:300]}")

def main():
    import hashlib, concurrent.futures as cf, threading
    if not KEY: sys.exit("QWEN_TTS_API_KEY not set")
    src, out = sys.argv[1], sys.argv[2]
    parts = chunks_with_breaks(open(src, encoding="utf-8").read())
    tmp = tempfile.mkdtemp(prefix="qwentts_")
    cache = os.environ.get("QWEN_TTS_CACHE", "")
    if cache: os.makedirs(cache, exist_ok=True)
    t0 = time.time()
    for g, d in (("gap", 0.4), ("seg", 1.2)):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", str(d), f"{tmp}/{g}.wav"], check=True)
    def cpath(c):
        h = hashlib.sha256(f"{MODEL}|{VOICE}|{RATE}|{INSTR}|{c}".encode()).hexdigest()[:24]
        return f"{cache}/{h}.mp3" if cache else ""
    billed = [0]; lock = threading.Lock(); base = [None]
    def do(i):
        c = parts[i][0]; f = f"{tmp}/{i:03d}.mp3"; cp = cpath(c)
        if cp and os.path.exists(cp) and os.path.getsize(cp) > 1000:
            subprocess.run(["cp", cp, f], check=True); u = {"characters": 0, "cached": True}
        elif base[0] is None:   # pick the first region that accepts key + model
            u = None
            for b in FALLBACK_BASES:
                try:
                    u = synth(c, f, b); base[0] = b; break
                except RegionReject as e:
                    print(f"qwen region rejected: {e}", file=sys.stderr)
            if base[0] is None: raise SystemExit("Qwen TTS: no region accepted the key/model")
            print(f"qwen using base {base[0]}", file=sys.stderr)
        else:
            u = synth(c, f, base[0])
        if cp and not os.path.exists(cp): subprocess.run(["cp", f, cp], check=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f, "-ar", "44100", "-ac", "1", f[:-4] + ".wav"], check=True)
        with lock:
            billed[0] += int((u or {}).get("characters", 0))
            print(f"qwen chunk {i+1}/{len(parts)} chars={len(c)} usage={u} t={time.time()-t0:.0f}s", file=sys.stderr, flush=True)
    # first uncached chunk alone (region detection), then the rest in parallel; any failure aborts all
    first = next((i for i in range(len(parts)) if not (cpath(parts[i][0]) and os.path.exists(cpath(parts[i][0])))), None)
    if first is not None: do(first)
    rest = [i for i in range(len(parts)) if i != first]
    with cf.ThreadPoolExecutor(int(os.environ.get("QWEN_TTS_WORKERS", "4"))) as ex:
        futs = [ex.submit(do, i) for i in rest]
        for fu in cf.as_completed(futs):
            try: fu.result()
            except BaseException as e:
                for x in futs: x.cancel()
                raise SystemExit(f"Qwen TTS aborted: {scrub(e)[:300]}")
    with open(f"{tmp}/list.txt", "w") as lst:
        for i, (c, seg_end) in enumerate(parts):
            lst.write(f"file '{tmp}/{i:03d}.wav'\n")
            if i < len(parts) - 1: lst.write(f"file '{tmp}/{'seg' if seg_end else 'gap'}.wav'\n")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{tmp}/list.txt", "-c:a", "libmp3lame", "-b:a", "128k", out], check=True)
    subprocess.run(["rm", "-rf", tmp])
    print(f"QWEN_TTS_OK base={base[0]} model={MODEL} voice={VOICE} chunks={len(parts)} billed_characters={billed[0]} seconds={time.time()-t0:.0f}", file=sys.stderr)

if __name__ == "__main__":
    main()
