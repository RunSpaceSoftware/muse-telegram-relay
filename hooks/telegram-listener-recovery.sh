#!/usr/bin/env bash
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
Q="$HOME/workspace/goals/telegram-bot-relay/hidden_files/queue.jsonl"
if [ -s "$Q" ]; then wake "owner telegram message queued (queue present)" "{\"queued_lines\":$(wc -l < "$Q")}"; exit 0; fi
out=$(bash "$HOME/workspace/goals/telegram-bot-relay/hidden_files/systemd/ensure_service.sh" 2>&1) || { log "listener service ensure failed" "{\"out\":\"$(echo "$out" | head -c 200 | tr '\n' ' ' | tr '"' "'")\"}"; wake "telegram listener service failed to ensure" "{\"out\":\"$(echo "$out" | head -c 200 | tr '\n' ' ' | tr '"' "'")\"}"; exit 0; }
if [ "$out" != "ok" ]; then log "listener service ensured" "{\"result\":\"$out\"}"; fi
silent "listener service $out, queue empty"