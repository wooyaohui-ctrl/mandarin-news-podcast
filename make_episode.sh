#!/usr/bin/env bash
# Build one episode: briefing -> script (LLM) -> speech (TTS) -> normalised MP3 -> cover -> optional RSS publish.
# Usage: make_episode.sh [YYYY-MM-DD] [source_briefing.md] [edge_voice]
# Output: $PODCAST_WORK_DIR/<date>/{script.txt, episode.mp3, cover.png, ...}
set -euo pipefail
. "$(dirname "$0")/config.sh"
DATE="${1:-$(date +%F)}"
SRC="${2:-$(expand_template "$BRIEFING_PATH_TEMPLATE" "$DATE")}"
VOICE="${3:-${EDGE_VOICE:-zh-CN-YunyangNeural}}"
RATE="${EDGE_RATE:-+5%}"
OUT="${OUT_DIR:-$PODCAST_WORK_DIR/$DATE}"   # OUT_DIR override for tests (never publish from it)
mkdir -p "$OUT"; OUT="$(realpath "$OUT")"
[ -s "$SRC" ] || { echo "Source not found: $SRC" >&2; exit 1; }
SRC="$(realpath "$SRC")"
PY="$PODCAST_PYTHON"

Y=${DATE:0:4}; M=$((10#${DATE:5:2})); D=$((10#${DATE:8:2}))
WD=$(LC_ALL=C date -d "$DATE" +%u)
WDS=(一 二 三 四 五 六 日); WDCN="星期${WDS[$((WD-1))]}"
DATE_CN="${Y}年${M}月${D}日，${WDCN}"

# Fill {PODCAST_TITLE}/{SOURCE_LABEL}/{DATE_CN} in a prompt template (stdout).
render() { sed -e "s/{PODCAST_TITLE}/$PODCAST_TITLE/g" -e "s/{SOURCE_LABEL}/$SOURCE_LABEL/g" -e "s/{DATE_CN}/$DATE_CN/g" "$1"; }

# 1) Script. LONG=0 (default): one short script (~18 min). LONG=1: ~60 min episode planned and written in
#    segments by build_long_script.py (also pulls public BBC/Guardian/Sky pages); falls back to the short script.
LONG="${LONG:-0}"; TARGET_CHARS="${TARGET_CHARS:-17000}"
SCRIPT_MODE=short
if [ "$LONG" = 1 ] && { [ ! -s "$OUT/script.txt" ] || [ "${FORCE_SCRIPT:-0}" = 1 ]; }; then
  [ "${FORCE_SCRIPT:-0}" = 1 ] && rm -f "$OUT/script.txt"
  if "$PY" "$PODCAST_HOME/build_long_script.py" "$OUT" "$DATE_CN" "$SRC" "$TARGET_CHARS" 2> "$OUT/long_script.log" && [ -s "$OUT/script.txt" ]; then
    SCRIPT_MODE=long
  else
    echo "WARN: long script failed (see $OUT/long_script.log); falling back to short script" | tee -a "$OUT/tts_fallback.log" >&2
    rm -f "$OUT/script.txt"
  fi
elif [ -s "$OUT/script.txt" ] && grep -q '^§§§$' "$OUT/script.txt"; then SCRIPT_MODE=long
fi
if [ ! -s "$OUT/script.txt" ] || { [ "${FORCE_SCRIPT:-0}" = 1 ] && [ "$SCRIPT_MODE" = short ]; }; then
  { render "$PODCAST_HOME/prompts/prompt_template.txt"; cat "$SRC"; echo "-----"
    printf '\n\n【输出方式】以上就是全部材料。不要运行任何命令、不要读写文件、不要上网。直接把最终口播稿（纯文本）作为你的回复完整输出，不要加任何说明、前言或代码块标记。\n'
  } > "$OUT/prompt.txt"
  : > "$OUT/llm.log"
  for try in 1 2 3; do
    rm -f "$OUT/script.txt"
    "$PY" "$PODCAST_HOME/llm.py" --out "$OUT/script.txt" --workdir "$OUT" --log "$OUT/llm.log" < "$OUT/prompt.txt" || true
    [ -s "$OUT/script.txt" ] && break
  done
  [ -s "$OUT/script.txt" ] || { echo "LLM did not produce script.txt; see $OUT/llm.log" >&2; exit 2; }
fi
# ear-friendly cleanup: strip markdown symbols / URLs
sed -i -E 's#https?://[^ ]+##g; s/[*#>`]//g; s/^[[:space:]]*[-•·][[:space:]]*//' "$OUT/script.txt"

# 2) Speech. TTS_BACKEND=qwen (default; needs QWEN_TTS_API_KEY) or edge. Qwen failure falls back to edge-tts
#    for the WHOLE episode, so one episode never mixes two voices.
TTS_BACKEND="${TTS_BACKEND:-qwen}"
export QWEN_TTS_MODEL="${QWEN_TTS_MODEL:-qwen-audio-3.0-tts-plus}"
export QWEN_TTS_VOICE="${QWEN_TTS_VOICE:-longanlufeng}"
USED_TTS=edge-tts
rm -f "$OUT/raw.mp3"
if [ "$TTS_BACKEND" = qwen ]; then
  export QWEN_TTS_CACHE="$OUT/tts_cache"   # re-runs reuse finished chunks (no re-billing)
  if [ -n "${QWEN_TTS_API_KEY:-}" ] && timeout "${QWEN_TTS_TIMEOUT:-1500}" "$PY" "$PODCAST_HOME/qwen_tts.py" "$OUT/script.txt" "$OUT/raw.mp3" 2> "$OUT/tts_qwen.log" && [ -s "$OUT/raw.mp3" ]; then
    USED_TTS="qwen:$QWEN_TTS_MODEL/$QWEN_TTS_VOICE"
  else
    echo "WARN: Qwen TTS failed (see $OUT/tts_qwen.log: $(grep -E 'aborted|failed|rejected|not set|HTTP' "$OUT/tts_qwen.log" 2>/dev/null | tail -1 | cut -c1-200)); falling back to edge-tts $VOICE for the whole episode" | tee -a "$OUT/tts_fallback.log" >&2
    rm -f "$OUT/raw.mp3"
  fi
fi
if [ ! -s "$OUT/raw.mp3" ]; then
  grep -v '^§§§$' "$OUT/script.txt" > "$OUT/script_edge.txt"
  "$PY" -m edge_tts --voice "$VOICE" --rate="$RATE" -f "$OUT/script_edge.txt" --write-media "$OUT/raw.mp3"
  USED_TTS="edge-tts:$VOICE"
fi
ffmpeg -y -loglevel error -i "$OUT/raw.mp3" -af "loudnorm=I=-16:TP=-1.5:LRA=11" -ar 44100 -ac 1 -b:a 96k \
  -metadata title="$PODCAST_TITLE $DATE" -metadata artist="$PODCAST_TITLE" "$OUT/episode.mp3"
rm -f "$OUT/raw.mp3"
[ -s "$OUT/episode.mp3" ] && rm -rf "$OUT/tts_cache"

# 3) Cover art (+ optional static-image MP4, MAKE_VIDEO=1)
"$PY" "$PODCAST_HOME/make_cover.py" "$Y年${M}月${D}日 ${WDCN}" "$OUT/cover.png"
if [ "${MAKE_VIDEO:-0}" = 1 ]; then
  ADUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/episode.mp3")
  ffmpeg -y -loglevel error -loop 1 -framerate 1 -i "$OUT/cover.png" -i "$OUT/episode.mp3" \
    -c:v libx264 -tune stillimage -preset veryfast -pix_fmt yuv420p -r 1 -c:a aac -b:a 128k -t "$ADUR" \
    -movflags +faststart "$OUT/episode.mp4"
fi
DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT/episode.mp3")
HZ=$( (grep -o -P "\\p{Han}" "$OUT/script.txt" || true) | wc -l)
BILLED=$( (grep -o "billed_characters=[0-9]*" "$OUT/tts_qwen.log" 2>/dev/null || true) | tail -1 | cut -d= -f2)
echo "Done: $OUT  duration=${DUR}s tts=$USED_TTS script=$SCRIPT_MODE chars=$(wc -m < "$OUT/script.txt") hanzi=$HZ billed=${BILLED:-0}"

# 4) Optional: publish to the private RSS feed
if [ "${PUBLISH_RSS:-0}" = 1 ]; then
  "$PY" "$PODCAST_HOME/publish_rss.py" "$DATE"
fi
