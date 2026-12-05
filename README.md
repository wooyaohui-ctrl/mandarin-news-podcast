# mandarin-news-podcast

A small, unattended pipeline that turns a **daily news briefing** into an **~18-minute Mandarin news podcast** and publishes it to a **private RSS feed** you can subscribe to in any podcast app.

**中文简介：** 这是一个自动化流水线：每天把一份新闻简报交给大模型改写成普通话口播稿（约 18 分钟），用千问 TTS（失败时自动改用 edge-tts）合成语音，响度标准化后生成 MP3 和封面，再发布到私人 RSS 订阅源，并在发布后自动验证订阅源和音频链接是否真的可以播放。大模型、语音和托管方式都可以通过环境变量替换。本项目是一位英国国民医疗体系（NHS）护士的个人项目，借助 AI 智能体搭建，不是商业软件。

## Honest note

This is a personal project. I am a clinical nurse specialist in myeloma care in the UK (NHS), not a professional software engineer. I built and keep it running with AI agents, for my own morning commute. It has one user. It has no tests beyond an offline smoke test (`selftest.sh`), the code is rough in places, and it has only been run on Linux with GNU `date`. Treat it as a working example, not a polished product. It does not use or contain any patient data and is unrelated to my clinical work.

## What it does

1. Waits until your daily briefing file exists and has stopped changing.
2. Has an LLM turn it into a spoken-word script (short, ~18 min; or a ~60 min segmented version with `LONG=1`).
3. Synthesises speech (Qwen-Audio TTS, falling back to edge-tts for the whole episode if anything fails).
4. Normalises loudness (-16 LUFS), saves a 96 kbps mono MP3, and draws a dated cover.
5. Publishes `feed.xml` + the MP3 to a private-by-obscurity site (GitHub Pages) and **verifies the live feed**.

What it does **not** do: fetch or write the briefing for you. You supply a text/Markdown file per day (`BRIEFING_PATH_TEMPLATE`). `LONG=1` additionally reads public BBC, Guardian and Sky News RSS feeds and pages (`gather_sources.py`); respect those publishers' terms and keep the output for personal use.

## Architecture

```mermaid
flowchart TD
    B[Daily briefing file<br/>BRIEFING_PATH_TEMPLATE] --> W{daily_run.sh<br/>wait until file is stable}
    X[Optional extra source<br/>e.g. weekend supplement] --> W
    W --> M[make_episode.sh]
    M --> L[llm.py<br/>codex / command / grok stub]
    L --> S[script.txt]
    S --> Q{TTS_BACKEND}
    Q -->|qwen| QT[qwen_tts.py<br/>chunked, cached, parallel]
    QT -->|any chunk fails| E[edge-tts<br/>whole episode, one voice]
    Q -->|edge| E
    QT --> F[ffmpeg loudnorm<br/>96k mono MP3]
    E --> F
    F --> C[make_cover.py]
    F --> P[publish_rss.py<br/>feed.xml + MP3]
    P --> G[(GitHub Pages repo<br/>random token path)]
    G --> V[daily_run.sh verifies<br/>live feed + MP3 stream]
    V --> ST[status.json]
    G --> A[Podcast app<br/>Pocket Casts, AntennaPod, ...]
```

## Setup

Requirements: Linux, Python 3.10+, `ffmpeg`/`ffprobe`, `curl`, `git`, a CJK font (Noto Sans CJK), and an LLM backend. Optional: the [`codex`](https://github.com/openai/codex) CLI signed in with your account, `gh` for pushing to GitHub.

```bash
git clone https://github.com/wooyaohui-ctrl/mandarin-news-podcast.git
cd mandarin-news-podcast
python3 -m venv venv && venv/bin/pip install -r requirements.txt
cp .env.example .env        # then edit .env
./selftest.sh               # offline smoke test, no keys needed
./make_episode.sh 2026-12-05 path/to/briefing.md   # build one episode by hand
```

Run it unattended from cron or a systemd timer a little before your briefing is normally ready:

```cron
30 5 * * *  /path/to/mandarin-news-podcast/daily_run.sh >/dev/null 2>&1
```

## Configuration

Everything is an environment variable, normally set in `.env` (see `.env.example` for the full list).

| Area | Variables | Notes |
|---|---|---|
| Source | `BRIEFING_PATH_TEMPLATE`, `EXTRA_BRIEFING_PATH_TEMPLATE`, `EXTRA_BRIEFING_WEEKDAYS` | `{date}`=YYYY-MM-DD, `{ymd}`=YYYYMMDD. Headlines written as `1. **Headline**` go into the episode description. |
| Identity | `PODCAST_TITLE`, `PODCAST_AUTHOR`, `SOURCE_LABEL`, `EPISODE_TITLE_SUFFIX` | Title/label are substituted into the prompts in `prompts/`. Avoid `/` and `&` in them. |
| LLM | `LLM_BACKEND` = `codex` (default), `command`, `grok` | See below. |
| TTS | `TTS_BACKEND` = `qwen` (default) or `edge`; `QWEN_TTS_API_KEY`, `QWEN_TTS_VOICE`, `EDGE_VOICE` | |
| Length | `LONG=0/1`, `TARGET_CHARS` | Default is the short ~18 min script. |
| RSS | `RSS_BACKEND` = `local` or `github-pages`, `RSS_REPO`, `RSS_BASE_URL`, `RSS_KEEP`, `PUBLISH_TIME` | |

### Pluggable LLM (`llm.py`)

`llm.py` reads a prompt on stdin and writes the reply to a file. Backends:

- **`codex` (default):** the OpenAI Codex CLI in non-interactive, read-only mode, using your own `codex login`. API-key variables are stripped from the child process unless `CODEX_KEEP_API_KEYS=1`. `CODEX_MODEL` and `CODEX_EFFORT` are optional.
- **`command`:** any CLI. `LLM_COMMAND='my-llm --no-tools'` receives the prompt on stdin and prints the script on stdout. This is the easiest way to plug in another model.
- **`grok` (optional, untested stub):** calls an OpenAI-compatible `/chat/completions` endpoint using `XAI_API_KEY`, `XAI_MODEL` (no default) and `XAI_BASE_URL`. I have **not** run this backend; check xAI's current API docs for model names, request shape and pricing (API use is billed per token) before relying on it.

Prompts are in `prompts/` and are written in Chinese for a UK-based Mandarin-speaking audience (they fix some British public-life terms, e.g. Universal Credit = 统一福利金). Edit them for your audience.

## Fallback behaviour

- **TTS:** Qwen runs in chunks (default 1500 characters, 4 parallel requests), each cached by text hash so a re-run never pays twice. If *any* chunk fails after retries, or no key is set, the whole episode is re-read by edge-tts so a single episode never mixes two voices. The reason goes to `tts_fallback.log`.
- **Regions:** `qwen_tts.py` tries other Qwen regions if the configured one rejects the key or model. I only ever tested it against the Token Plan endpoint in `.env.example`; the other endpoints in `FALLBACK_BASES` are untested.
- **Long script:** with `LONG=1`, if planning or writing fails, it falls back to the short single-call script. Segments that fail are skipped; opening and closing are guaranteed.
- **Sources:** if only one of two sources (main + extra) arrives before the deadline, the episode is built from that one. If none arrives, the run records `failed` in `status.json`.
- **Retries:** `daily_run.sh` retries `make_episode.sh` once.

## Feed verification

After publishing, `daily_run.sh` polls the live feed (up to 15 min) until it: parses as XML, shows today's date in the newest `<title>`, and its MP3 answers `HEAD` with 200 **and** a range request with 206. Only then is `status.json` set to `done`. If hosting is `local`, there is nothing to verify and it says so.

## Privacy model (read this)

The feed lives under a random 32-hex path generated on first run and stored in `work/rss_state.json` (git-ignored). `robots.txt` disallows crawling and the feed is marked `itunes:block`. **This is obscurity, not authentication**: anyone with the URL can listen, and a free GitHub Pages site needs a public repo. Keep the feed URL private and use a separate repo for it, never this one. The publisher force-pushes a single orphan commit each time, so old episodes are really deleted. Git authentication comes from the `gh` credential helper or your own git setup; no token is written into any file or remote URL.

## Files

| File | Purpose |
|---|---|
| `daily_run.sh` | Unattended runner: wait, build, publish, verify, status |
| `make_episode.sh` | One episode: script, speech, MP3, cover, optional publish |
| `llm.py` | Pluggable LLM runner |
| `build_long_script.py`, `gather_sources.py` | Optional ~60 min segmented script with public web sources |
| `qwen_tts.py` | Chunked, cached, parallel Qwen-Audio TTS |
| `publish_rss.py` | Builds and deploys the private feed |
| `make_cover.py`, `make_square_art.py` | Episode cover and feed artwork |
| `prompts/` | Script prompt and style rules |
| `selftest.sh` | Offline smoke test |

## Licence

MIT. See `LICENSE`.
