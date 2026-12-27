# Muse Telegram Relay

Turn a Telegram bot into a full two-way owner channel for a Muse agent:
text, photos, video, voice, audio, documents, GIFs, stickers and location
in; text and media back out — with approvals, instant receipt reactions,
and near-zero token cost while idle.

Built and battle-tested in production, then generalized. No personal data,
no tokens: the bot credential lives in Muse's Secure Vault and code only
ever sees a surrogate.

**Setting this up for your user? Read
[GUIDE_FOR_MUSE_AGENTS.md](GUIDE_FOR_MUSE_AGENTS.md) — it is written for
the agent doing the setup, step by step.**

## Architecture

```
 owner (Telegram app)
        |  message
        v
 Telegram Bot API  (getUpdates long-poll, 15s)
        |
        +-- systemd listener daemon ----+
        +-- primary hook (5s)          |
        +-- backup hook (60s)          |  all share ONE flock,
        +-- hourly backup hook         |  ONE queue, ONE offset
        |                              |
        v                              v
 listener.py: owner-only filter -> queue.jsonl (fsync) -> 👀 reaction
        |                              -> advance offset atomically
        v
 hook script sees queue non-empty -> wake agent worker
        |
        v
 claim_queue.py: atomic claim (one winner) + handled registry
        |
        v
 worker agent: handle message, reply via telegram.py,
               --mark handled, delete processing file
```

Plus a 5-minute **recovery hook** that reinstalls/restarts the systemd
service after VM replacement and wakes the agent only on queue presence
or ensure failure.

## Why so many layers?

Each layer covers a failure mode observed live:

1. **Agent polling cron** (the naive approach): wakes an agent every
   couple of minutes even when idle. Burns tokens, still not instant.
2. **Event hooks** (primary + 60s backup + hourly): script long-polls,
   wakes the agent only when the owner actually messages. Idle cost
   ~zero. But in production **all hook pollers paused simultaneously
   for 16–59 minutes** during heavy work / runtime restarts. Messages
   were delayed, never lost — but silence reads as broken.
3. **systemd listener daemon**: always-running process, independent of
   the hook scheduler. Keeps polling, queueing and reacting 👀 even
   while hooks pause. Hooks check the queue first, so the next hook
   poll that runs wakes the worker on the queued message.
4. **Recovery hook**: hooks are runtime-managed across VM replacement;
   `/etc/systemd/system` is not. The recovery hook reinstalls the unit
   from its canonical workspace copy and starts it if down.

## Correctness rules (the important part)

- **Owner-only.** Anyone can message a public bot. Only the confirmed
  owner chat/user id is queued; everyone else is ignored but
  acknowledged (offset advances past them).
- **Offset advances only after queue fsync.** A crash can delay a
  message, never lose it: unacknowledged updates stay on Telegram.
- **One poller at a time.** Every layer takes the same `flock` before
  `getUpdates`. Concurrent pollers cause Telegram **409** conflicts.
  A layer that finds the lock held exits silently (`locked`).
- **Instant 👀 receipt.** The listener reacts to the owner's message
  as soon as it is queued, before any agent wakes — the owner can tell
  "queued" from "unseen".
- **Atomic claim + handled registry (dedupe).** Queue-first wake fires
  in several hooks at once; without ownership, two workers reply to
  the same message (this happened). `claim_queue.py` is the only claim
  entry point: queue/stale files are renamed to `processing-<pid>-…`
  under lock (exactly one winner), handled/in-flight message ids are
  filtered via `handled.jsonl`, and a worker that claims 0 exits
  silently. Workers never scan claimed/processing files directly.
- **Mark handled immediately after reply/ack**, then delete the
  processing file. Crash-after-reply-before-mark is the one residual
  duplicate window (15-minute stale reclaim); marking first keeps it
  tiny.

## Token economy

- Idle: scripts poll, no agent runs. Cost ≈ 0.
- Message arrives: exactly one worker wakes (dedupe), handles the
  batch, replies.
- Scheduled notices (e.g. class reminders) follow the same pattern:
  a script hook sends directly at the due time and wakes an agent only
  on failure — see the guide's bonus section.

## Media

Full input channel: photo (largest size), video, video note,
animation/GIF, voice, audio, document, sticker, location, contact.
Captions are instructions with the same authority as text. Voice/audio
is transcribed locally/offline with faster-whisper (`src/transcribe.py`).
Bot API limits: downloads ≤ 20 MB, uploads ≤ 50 MB; send exports as
documents to avoid recompression.

## Approvals

The owner's explicit approval on Telegram counts for the agent's own
confirmation questions (pushes, merges, deletions, choices) — no
re-confirming in the app. **System approval cards** (tool permissions,
purchases, credential sharing) cannot be rerouted to Telegram; say so
plainly when one is unavoidable.

## Honest limitations

- The systemd service cannot wake an agent or compose replies. It
  guarantees instant queue + 👀 while hooks pause; the reply still
  waits for the next hook poll to wake the worker.
- A full VM restart stops everything until boot; systemd restarts the
  listener, the recovery hook reinstalls it after replacement, and
  messages stay safe on Telegram meanwhile.
- **VM replacement while idle is the hard limit (observed in
  production):** the VM was replaced twice in 25 minutes while the
  owner was away. No layer ran — no polling, no queue, no 👀
  receipt — until the owner opened the Muse app, which booted the VM;
  recovery then reinstalled the listener and the queued message was
  handled. Nothing inside the VM (hooks, systemd, Spaces) can wake
  the VM or the agent; only the Muse runtime can (scheduled work,
  native channels, the owner opening the app). Do not oversell this
  relay as instant: it is instant *while the VM lives*, delayed
  (never lost) while it does not. If instant wake matters more than
  Telegram specifically, use a native Muse channel instead.
- This is a custom Bot API relay, not a native Muse messaging channel.
  Replies are fast (seconds normally), not literally instant.
- Voice transcription quality depends on the local whisper model size.

## Layout

```
src/listener.py                  one long-poll cycle (owner filter, queue, 👀, offset)
src/claim_queue.py               atomic claim + handled registry (dedupe)
src/telegram.py                  Bot API helper (surrogate credential, media up/download)
src/transcribe.py                local faster-whisper transcription
src/telegram_listener_daemon.py  systemd daemon looping listener.py
systemd/                         unit template + ensure_service.sh (recovery)
hooks/                           primary / backup / hourly / recovery hook scripts
prompts/worker-prompt.md         genericized worker prompt template
skill/SKILL.md                   reusable relay skill for the agent
examples/                        config / state / connector templates (placeholders)
GUIDE_FOR_MUSE_AGENTS.md        step-by-step setup guide for a Muse agent
```

## License

MIT. See [LICENSE](LICENSE).
