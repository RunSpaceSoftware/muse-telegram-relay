#!/usr/bin/env bash
# Idempotent install/start of the Telegram listener service.
# Canonical unit lives in the workspace (survives VM replacement);
# /etc/systemd/system does not. Run by the recovery hook and manually.
# Prints one word: ok | installed | restarted | failed:<detail>
set -u
SRC="${TELEGRAM_UNIT_SRC:-$HOME/workspace/goals/telegram-bot-relay/hidden_files/systemd/muse-telegram-listener.service}"
DST="/etc/systemd/system/muse-telegram-listener.service"
changed=0
if ! cmp -s "$SRC" "$DST" 2>/dev/null; then
  cp "$SRC" "$DST" || { echo "failed:cp"; exit 1; }
  systemctl daemon-reload || { echo "failed:daemon-reload"; exit 1; }
  systemctl enable muse-telegram-listener.service >/dev/null 2>&1 || true
  changed=1
fi
if systemctl is-active --quiet muse-telegram-listener.service; then
  if [ "$changed" = 1 ]; then
    systemctl restart muse-telegram-listener.service || { echo "failed:restart"; exit 1; }
    echo "installed"
  else
    echo "ok"
  fi
else
  systemctl reset-failed muse-telegram-listener.service >/dev/null 2>&1 || true
  systemctl start muse-telegram-listener.service || { echo "failed:start"; exit 1; }
  if [ "$changed" = 1 ]; then echo "installed"; else echo "restarted"; fi
fi
