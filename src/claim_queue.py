#!/usr/bin/env python3
"""Atomically claim queued Telegram updates for ONE relay worker.

Dedupe design (added after duplicate replies in production):
- queue.jsonl -> processing-<pid>-<ts>.jsonl rename under listener.lock.
- Stale claimed-*.jsonl / processing-*.jsonl (>15 min, crashed worker)
  are renamed to processing-<pid>-... under the same lock: one winner.
  Fresh claimed/processing files belong to another worker: skipped.
  Workers must NEVER scan or handle claimed-*.jsonl directly.
- handled.jsonl registry: ids marked handled are skipped forever
  (last 500 kept); ids claimed in-flight <15 min are skipped too,
  so a requeued copy cannot be handled twice concurrently.
- If claimed == 0, the worker must exit silently: no reply, no ack.

Usage:
  claim_queue.py                 claim; prints JSON {claimed,path,paths,updates,...}
  claim_queue.py --mark <id>...  mark message_ids handled after reply/ack
Worker deletes its processing file(s) only after marking handled.
On failure before reply: leave processing file; it goes stale in
15 min and is reclaimed (in-flight entry expires at the same time).
"""
import fcntl
import glob
import json
import os
import sys
import time

BASE = os.environ.get("TELEGRAM_RELAY_BASE") or os.path.dirname(os.path.abspath(__file__))
QUEUE = os.path.join(BASE, "queue.jsonl")
LOCK = os.path.join(BASE, "listener.lock")
HANDLED = os.path.join(BASE, "handled.jsonl")
HANDLED_LOCK = os.path.join(BASE, "handled.lock")
STALE_SECS = 900
KEEP_HANDLED = 500


def msg_id(update):
    msg = update.get("message") or {}
    return msg.get("message_id")


def read_registry():
    entries = []
    if os.path.exists(HANDLED):
        with open(HANDLED) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    return entries


def write_registry(entries):
    handled = [e for e in entries if e.get("state") == "handled"][-KEEP_HANDLED:]
    inflight = [e for e in entries if e.get("state") == "inflight"
                and time.time() - e.get("ts", 0) < STALE_SECS]
    tmp = HANDLED + ".tmp"
    with open(tmp, "w") as f:
        for e in handled + inflight:
            f.write(json.dumps(e) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, HANDLED)


def mark(ids):
    with open(HANDLED_LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        entries = [e for e in read_registry() if e.get("id") not in ids]
        now = int(time.time())
        entries += [{"id": i, "state": "handled", "ts": now} for i in ids]
        write_registry(entries)
    print(json.dumps({"marked": ids}))


def claim():
    pid = os.getpid()
    now = time.time()
    paths = []
    with open(LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        # Stale leftovers first (crashed workers), then fresh queue.
        candidates = []
        for pat in ("claimed-*.jsonl", "processing-*.jsonl"):
            for p in sorted(glob.glob(os.path.join(BASE, pat))):
                if now - os.path.getmtime(p) > STALE_SECS:
                    candidates.append(p)
        if os.path.exists(QUEUE) and os.path.getsize(QUEUE) > 0:
            candidates.append(QUEUE)
        for src in candidates:
            dst = os.path.join(BASE, f"processing-{pid}-{int(now)}-{os.path.basename(src)}")
            try:
                os.replace(src, dst)
            except FileNotFoundError:
                continue  # another worker won
            paths.append(dst)
        if not paths:
            print(json.dumps({"claimed": 0, "path": None, "paths": [], "updates": []}))
            return
        updates, seen = [], set()
        for p in paths:
            with open(p) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    u = json.loads(line)
                    mid = msg_id(u)
                    if mid is not None and mid in seen:
                        continue
                    seen.add(mid)
                    updates.append(u)
        # Filter handled / in-flight, register survivors in-flight,
        # all under handled.lock so --mark cannot race the check.
        with open(HANDLED_LOCK, "w") as hlock:
            fcntl.flock(hlock, fcntl.LOCK_EX)
            entries = read_registry()
            done = {e["id"] for e in entries if e.get("state") == "handled"}
            flying = {e["id"] for e in entries if e.get("state") == "inflight"
                      and now - e.get("ts", 0) < STALE_SECS}
            kept, skipped = [], 0
            for u in updates:
                mid = msg_id(u)
                if mid is not None and (mid in done or mid in flying):
                    skipped += 1
                else:
                    kept.append(u)
            entries += [{"id": msg_id(u), "state": "inflight", "ts": int(now)}
                        for u in kept if msg_id(u) is not None]
            write_registry(entries)
    if not kept:
        for p in paths:
            os.unlink(p)
        print(json.dumps({"claimed": 0, "path": None, "paths": [],
                          "updates": [], "skipped_handled": skipped}))
        return
    print(json.dumps({"claimed": len(kept), "path": paths[0], "paths": paths,
                      "updates": kept, "skipped_handled": skipped}))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--mark":
        mark([int(x) for x in sys.argv[2:]])
    else:
        claim()
