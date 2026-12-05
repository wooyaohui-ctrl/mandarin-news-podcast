#!/usr/bin/env bash
# Shared configuration. Sourced by daily_run.sh and make_episode.sh.
# Loads .env (if present) and sets defaults. Nothing secret lives in this file.
PODCAST_HOME="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "${ENV_FILE:-$PODCAST_HOME/.env}" ]; then
  set -a; . "${ENV_FILE:-$PODCAST_HOME/.env}"; set +a
fi
export PODCAST_HOME
export PODCAST_WORK_DIR="${PODCAST_WORK_DIR:-$PODCAST_HOME/work}"
export PODCAST_TZ="${PODCAST_TZ:-Europe/London}"
export TZ="$PODCAST_TZ"
if [ -z "${PODCAST_PYTHON:-}" ]; then
  if [ -x "$PODCAST_HOME/venv/bin/python" ]; then PODCAST_PYTHON="$PODCAST_HOME/venv/bin/python"; else PODCAST_PYTHON="$(command -v python3)"; fi
fi
export PODCAST_PYTHON
export PODCAST_TITLE="${PODCAST_TITLE:-每日新闻播客}"
export PODCAST_AUTHOR="${PODCAST_AUTHOR:-Your Name}"
export SOURCE_LABEL="${SOURCE_LABEL:-每日简报}"
export BRIEFING_PATH_TEMPLATE="${BRIEFING_PATH_TEMPLATE:-$PODCAST_HOME/examples/briefing.example.md}"

# expand_template "<path with {date} and/or {ymd}>" YYYY-MM-DD  -> prints the path
expand_template() {
  local p="$1" d="$2"
  p="${p//\{date\}/$d}"; p="${p//\{ymd\}/${d//-/}}"
  printf '%s' "$p"
}
