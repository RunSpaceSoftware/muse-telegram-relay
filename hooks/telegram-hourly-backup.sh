#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
Q="$HOME/workspace/goals/telegram-bot-relay/hidden_files/queue.jsonl"
if [ -s "$Q" ]; then wake "owner telegram message queued (queue present)" "{\"queued_lines\":$(wc -l < "$Q")}"; exit 0; fi
stale=$(find "$HOME/workspace/goals/telegram-bot-relay/hidden_files" -maxdepth 1 \( -name 'claimed-*.jsonl' -o -name 'processing-*.jsonl' \) -mmin +15 -print -quit 2>/dev/null || true)
if [ -n "$stale" ]; then wake "stale claimed telegram queue leftover" "{\"file\":\"$(basename "$stale")\"}"; exit 0; fi
out=$(python3 ~/workspace/goals/telegram-bot-relay/hidden_files/listener.py 2>/tmp/tg-listener-hourly.err) || { log "listener crash" "{\"err\":\"$(head -c 300 /tmp/tg-listener-hourly.err | tr '\n' ' ' | tr '"' "'")\"}"; silent "listener crash"; exit 0; }
wake=$(echo "$out" | python3 -c "import json,sys; print(json.load(sys.stdin).get('wake'))")
err=$(echo "$out" | python3 -c "import json,sys; print(json.load(sys.stdin).get('error') or '')")
if [ "$wake" = "True" ]; then
  wake "owner telegram message queued (hourly backup)" "$out"
elif [ -n "$err" ] && [ "$err" != "locked" ]; then
  log "listener error" "{\"err\":\"$(echo "$err" | tr '"' "'")\"}"
  silent "listener error: $err"
else
  silent "no owner messages"
fi