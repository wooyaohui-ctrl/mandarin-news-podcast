#!/usr/bin/env bash
# Unattended daily runner: waits for the briefing file(s), builds the episode, publishes it, verifies the live feed,
# and records the outcome in $PODCAST_WORK_DIR/<date>/status.json.
# Usage: daily_run.sh [YYYY-MM-DD]
# Run it from cron/systemd shortly before the briefing is normally ready, e.g.:
#   30 5 * * *  /path/to/daily_run.sh >/dev/null 2>&1
. "$(dirname "$0")/config.sh"
D="${1:-$(date +%F)}"
DIR="$PODCAST_WORK_DIR/$D"; mkdir -p "$DIR"
ST="$DIR/status.json"; LOG="$PODCAST_WORK_DIR/run-$D.log"
PY="$PODCAST_PYTHON"
DOW=$(date -d "$D" +%u)   # 1=Mon .. 7=Sun
TITLE_DATE="$(date -d "$D" +%Y)年$((10#$(date -d "$D" +%m)))月$((10#$(date -d "$D" +%d)))日"
# Live feed URL (empty when no hosting is configured). FEED_URL in .env overrides.
FEED="${FEED_URL:-$("$PY" "$PODCAST_HOME/publish_rss.py" --feed-url 2>/dev/null)}"

status(){ "$PY" - "$ST" "$@" <<'PYEOF'
import json,sys,time,os
p=sys.argv[1]; d=json.load(open(p)) if os.path.exists(p) else {}
for kv in sys.argv[2:]:
    k,v=kv.split("=",1); d[k]=v
d["updated"]=time.strftime("%Y-%m-%dT%H:%M:%S%z")
json.dump(d,open(p+".tmp","w"),ensure_ascii=False,indent=1); os.replace(p+".tmp",p)
PYEOF
}
in_feed(){ [ -n "$FEED" ] && curl -s "$FEED?x=$RANDOM" | grep -q "<title>${TITLE_DATE}"; }

# single instance per day
exec 9>"$DIR/.runner.lock"; flock -n 9 || exit 0
if in_feed; then status state=done note=already_in_feed; exit 0; fi
status state=waiting pid=$$ started="$(date -Iseconds)"
exec >>"$LOG" 2>&1
echo "daily_run.sh start $(date -Iseconds) date=$D"

stable(){ # file, quiet minutes: true when the file has not changed for that long
  local p="$1" q="$2" m
  [ -s "$p" ] || return 1
  m=$(stat -c %Y "$p"); [ $(( $(date +%s) - m )) -ge $((q*60)) ]
}
MAIN="$(expand_template "$BRIEFING_PATH_TEMPLATE" "$D")"
EXTRA=""
if [ -n "${EXTRA_BRIEFING_PATH_TEMPLATE:-}" ] && [[ " ${EXTRA_BRIEFING_WEEKDAYS:-6} " == *" $DOW "* ]]; then
  EXTRA="$(expand_template "$EXTRA_BRIEFING_PATH_TEMPLATE" "$D")"   # e.g. a weekend supplement
fi
MIN_BYTES="${BRIEFING_MIN_BYTES:-2000}"; QUIET="${BRIEFING_QUIET_MINUTES:-5}"
main_ok(){ [ -s "$MAIN" ] && [ "$(stat -c%s "$MAIN")" -gt "$MIN_BYTES" ] && stable "$MAIN" "$QUIET"; }
extra_ok(){ [ -n "$EXTRA" ] && stable "$EXTRA" "$QUIET"; }
deadline=$(( $(date +%s) + ${BRIEFING_WAIT_HOURS:-2}*3600 ))
while :; do
  if [ -n "$EXTRA" ]; then main_ok && extra_ok && break; else main_ok && break; fi
  [ "$(date +%s)" -ge "$deadline" ] && break
  sleep 120
done
SRC=""; NOTE=""
if [ -n "$EXTRA" ]; then
  if main_ok && extra_ok; then
    { echo "# ${SOURCE_LABEL}"; echo; cat "$MAIN"; echo; echo "# ${EXTRA_SOURCE_LABEL:-Supplement}"; echo; cat "$EXTRA"; } > "$DIR/source_combined.md"
    SRC="$DIR/source_combined.md"; NOTE=main+extra
  elif main_ok; then NOTE=main_only_extra_missing
  elif extra_ok; then { echo "# ${EXTRA_SOURCE_LABEL:-Supplement}"; echo; cat "$EXTRA"; } > "$DIR/source_combined.md"; SRC="$DIR/source_combined.md"; NOTE=extra_only
  else status state=failed error=no_briefing; exit 0; fi
else
  if main_ok; then NOTE=main; else status state=failed error=no_briefing; exit 0; fi
fi
status state=building sources=$NOTE
cd "$PODCAST_HOME" || exit 1
rc=1
for attempt in 1 2; do
  echo "Starting make_episode.sh attempt $attempt at $(date -Iseconds)"
  PUBLISH_RSS=1 ./make_episode.sh "$D" $SRC; rc=$?
  echo "make_episode.sh exited $rc at $(date -Iseconds)"
  [ $rc = 0 ] && break
done
DONE=$(grep "^Done: $DIR " "$LOG" | tail -1)
if [ $rc != 0 ]; then
  ERR=$(grep -iE "error|expired|login|auth|fail" "$LOG" | tail -3 | tr '\n' ' ' | cut -c1-400)
  status state=failed error="make_episode exit $rc: $ERR"; exit 0
fi
DUR=$(sed -n 's/.*duration=\([0-9.]*\)s.*/\1/p' <<<"$DONE"); TTS=$(sed -n 's/.*tts=\([^ ]*\).*/\1/p' <<<"$DONE"); SCR=$(sed -n 's/.*script=\([^ ]*\).*/\1/p' <<<"$DONE")
FB=$(tail -2 "$DIR/tts_fallback.log" 2>/dev/null | tr '\n' ' ' | cut -c1-300)
status state=verifying duration_s="$DUR" tts="$TTS" script="$SCR" fallback="$FB"

# Feed verification: poll the live feed until it parses as XML, shows today's title, and the MP3 answers
# HEAD with 200 and a range request with 206 (i.e. it can really stream). Up to 45 x 20 s = 15 min.
if [ -z "$FEED" ]; then status state=done note=published_locally_no_feed_url_to_verify; exit 0; fi
for i in $(seq 1 45); do
  X=$(curl -s "$FEED?x=$RANDOM")
  if echo "$X" | "$PY" -c 'import sys,xml.dom.minidom as m;m.parseString(sys.stdin.buffer.read())' 2>/dev/null; then
    TITLE=$(echo "$X" | "$PY" -c '
import sys,xml.etree.ElementTree as E
it=E.fromstring(sys.stdin.buffer.read()).find("channel/item")
print(it.findtext("title")); print(it.find("enclosure").get("url"))')
    T1=$(sed -n 1p <<<"$TITLE"); URL=$(sed -n 2p <<<"$TITLE")
    if [[ "$T1" == ${TITLE_DATE}* ]]; then
      c1=$(curl -s -o /dev/null -w '%{http_code}' -I "$URL"); c2=$(curl -s -o /dev/null -w '%{http_code}' -r 0-99 "$URL")
      if [ "$c1" = 200 ] && [ "$c2" = 206 ]; then status state=done title="$T1"; echo "verified $T1 $(date -Iseconds)"; exit 0; fi
    fi
  fi
  sleep 20
done
status state=failed error="published but feed did not show today's episode within 15 min"
