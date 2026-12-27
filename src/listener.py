#!/usr/bin/env python3
"""One long-poll cycle for the Telegram owner relay hook.

Reads state.json offset, long-polls getUpdates, appends owner updates to
queue.jsonl (durable, fsync), then advances the offset atomically.
Non-owner updates are ignored but acknowledged. Prints one JSON line:
{"wake": bool, "queued": n, "seen": n, "error": str|null}
Dry-run (HATCH_HOOK_DRY_RUN=1): peek with timeout 0, change nothing.
"""
import fcntl
import json
import os
import sys

sys.path.insert(0, os.environ.get("TELEGRAM_HELPER_DIR", os.path.dirname(os.path.abspath(__file__))))
from telegram import call  # noqa: E402

BASE = os.environ.get("TELEGRAM_RELAY_BASE") or os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("TELEGRAM_STATE") or os.path.join(BASE, "state.json")
QUEUE = os.path.join(BASE, "queue.jsonl")
LOCK = os.path.join(BASE, "listener.lock")
OWNER = int(os.environ["OWNER_CHAT_ID"])  # set in config; see examples/config.example.env


def atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def process_updates(updates, queue_path=QUEUE):
    """Append owner updates to queue; return (queued, max_update_id|None)."""
    queued = 0
    max_id = None
    owner = []
    for u in updates:
        uid = u.get("update_id")
        if uid is not None:
            max_id = uid if max_id is None else max(max_id, uid)
        msg = u.get("message") or {}
        if (msg.get("from") or {}).get("id") == OWNER and (msg.get("chat") or {}).get("id") == OWNER:
            owner.append(u)
    if owner:
        with open(queue_path, "a") as f:
            for u in owner:
                f.write(json.dumps(u) + "\n")
            f.flush()
            os.fsync(f.fileno())
        queued = len(owner)
    return queued, max_id


def main():
    dry = os.environ.get("HATCH_HOOK_DRY_RUN") == "1"
    with open(LOCK, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(json.dumps({"wake": False, "queued": 0, "seen": 0, "error": "locked"}))
            return
        with open(STATE) as f:
            state = json.load(f)
        offset = state["next_update_offset"]
        result = call("getUpdates", {
            "offset": offset,
            "timeout": 0 if dry else 15,
            "limit": 100,
            "allowed_updates": ["message"],
        })
        if not result.get("ok"):
            print(json.dumps({"wake": False, "queued": 0, "seen": 0,
                              "error": f"getUpdates {result.get('error_code')}: {result.get('description', '')[:200]}"}))
            return
        updates = result.get("result", [])
        if dry:
            owner = sum(1 for u in updates
                        if ((u.get("message") or {}).get("from") or {}).get("id") == OWNER)
            print(json.dumps({"wake": False, "queued": 0, "seen": len(updates),
                              "owner_pending": owner, "dry_run": True, "error": None}))
            return
        queued, max_id = process_updates(updates)
        if queued:
            # Instant ack so the owner sees receipt even if agent wake is delayed.
            for u in updates:
                msg = u.get("message") or {}
                if (msg.get("from") or {}).get("id") == OWNER:
                    try:
                        call("setMessageReaction", {
                            "chat_id": OWNER,
                            "message_id": msg.get("message_id"),
                            "reaction": [{"type": "emoji", "emoji": "👀"}],
                        })
                    except Exception:
                        pass
        if max_id is not None and max_id + 1 > offset:
            state["next_update_offset"] = max_id + 1
            state["last_processed_update_id"] = max_id
            atomic_write(STATE, json.dumps(state))
        print(json.dumps({"wake": queued > 0, "queued": queued,
                          "seen": len(updates), "error": None}))


if __name__ == "__main__":
    main()
