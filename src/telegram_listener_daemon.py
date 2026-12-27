#!/usr/bin/env python3
"""Always-running Telegram owner-relay listener (systemd layer).

Loops the existing one-cycle listener.py, which owns all correctness:
owner-only filtering (OWNER_CHAT_ID), flock so hooks/service never poll
concurrently (no Telegram 409), queue.jsonl fsync before offset
advance, instant 👀 reaction on queue. This daemon only adds
continuity independent of the hook scheduler: if hooks pause, this
process keeps long-polling, queues messages and reacts; the next hook
poll that runs wakes the agent on queue presence.

Credential: listener.py -> telegram.py -> dynamic_credentials authd
surrogate (hsurr:), swapped by the egress proxy. No secret is read,
stored or logged here. Proxy/authd endpoints come from the unit env
(unauthenticated egress proxy, same pattern as other Muse services).
"""
import json
import os
import signal
import subprocess
import sys
import time

BASE = os.environ.get("TELEGRAM_RELAY_BASE") or os.path.dirname(os.path.abspath(__file__))
LISTENER = os.path.join(BASE, "listener.py")
HEARTBEAT = os.path.join(BASE, "heartbeat.json")
STOP = False


def _stop(signum, frame):
    global STOP
    STOP = True


signal.signal(signal.SIGTERM, _stop)
signal.signal(signal.SIGINT, _stop)


def heartbeat(state):
    tmp = HEARTBEAT + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, HEARTBEAT)
    except OSError:
        pass


def main():
    backoff = 5
    cycles = queued_total = errors = 0
    print("telegram listener daemon starting", flush=True)
    while not STOP:
        started = time.time()
        try:
            proc = subprocess.run(
                [sys.executable, LISTENER],
                capture_output=True, text=True, timeout=50,
            )
            out = (proc.stdout or "").strip().splitlines()
            result = json.loads(out[-1]) if out else {}
        except Exception as exc:  # subprocess/timeout/parse: back off, retry
            result = {"wake": False, "queued": 0, "error": f"daemon: {exc}"[:200]}
        cycles += 1
        err = result.get("error")
        queued = int(result.get("queued") or 0)
        queued_total += queued
        if queued:
            print(f"queued {queued} owner message(s); total {queued_total}", flush=True)
        if err and err != "locked":
            errors += 1
            print(f"listener error: {err}", flush=True)
            heartbeat({"ts": int(time.time()), "cycles": cycles,
                       "queued_total": queued_total, "errors": errors,
                       "last_error": err})
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue
        backoff = 5
        heartbeat({"ts": int(time.time()), "cycles": cycles,
                   "queued_total": queued_total, "errors": errors,
                   "last_error": None, "locked": err == "locked"})
        # Long-poll already waited ~15s when idle; brief pause avoids a
        # tight loop when a hook holds the lock or messages stream in.
        elapsed = time.time() - started
        time.sleep(2 if err == "locked" else max(0.5, min(2.0, 16 - elapsed)))
    print("telegram listener daemon stopping", flush=True)


if __name__ == "__main__":
    main()
