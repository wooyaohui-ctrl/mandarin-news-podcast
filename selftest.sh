#!/usr/bin/env bash
# Offline smoke test: no API keys, no network, no real LLM. Needs ffmpeg and the Python packages in requirements.txt.
set -euo pipefail
cd "$(dirname "$0")"
export PODCAST_WORK_DIR="$(mktemp -d)" RSS_BACKEND=local PODCAST_TITLE="测试播客" PODCAST_AUTHOR="Test" ENV_FILE=/dev/null
PY="${PODCAST_PYTHON:-$(command -v python3)}"
D=2026-01-02
mkdir -p "$PODCAST_WORK_DIR/$D"
echo "[1/4] llm.py command backend"
echo "hello" | LLM_BACKEND=command LLM_COMMAND=cat "$PY" llm.py --out "$PODCAST_WORK_DIR/reply.txt" && grep -q hello "$PODCAST_WORK_DIR/reply.txt"
echo "[2/4] cover art"
"$PY" make_cover.py "2026年1月2日 星期五" "$PODCAST_WORK_DIR/cover.png"
echo "[3/4] fake episode + RSS build"
ffmpeg -y -loglevel error -f lavfi -i "sine=frequency=440:duration=3" "$PODCAST_WORK_DIR/$D/episode.mp3"
"$PY" publish_rss.py "$D" --build-only
FEED=$(find "$PODCAST_WORK_DIR/rss_site" -name feed.xml)
"$PY" -c 'import sys,xml.dom.minidom as m;m.parse(sys.argv[1]);print("feed.xml is well-formed")' "$FEED"
echo "[4/4] TTS chunking"
"$PY" -c 'import qwen_tts;print(len(qwen_tts.chunks_with_breaks("你好。世界。\n\n§§§\n\n再见。")),"chunks")'
echo "selftest OK"
