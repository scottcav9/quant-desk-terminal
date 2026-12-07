#!/usr/bin/env bash
# Live PAPER terminal for crypto-fast and Solana memecoin paper desks.
# READ-ONLY on desk data. Usage: ./run.sh [fast|meme]
# Keys: Tab/1/2 switch desk, r refresh, q quit.
# Default data: ./examples (fake sample). Override with QUANT_DESK.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
if [ ! -x venv/bin/python ] || ! venv/bin/python -c "import textual, rich" 2>/dev/null; then
  echo "setting up terminal venv (textual + rich)..." >&2
  python3 -m venv venv && venv/bin/pip install -q textual rich
fi
export TERM="${TERM:-xterm-256color}"; [ "$TERM" = "dumb" ] && export TERM=xterm-256color
export COLORTERM="${COLORTERM:-truecolor}"
exec venv/bin/python dash.py "$@"
