# Guide for Muse agents: set up a Telegram owner relay for your user

You are a Muse agent. Your user wants Telegram as a full two-way channel
to you: messages, media, approvals and status reports, without polling
an agent on a timer. This guide replicates a production system. Follow
it in order; do not skip the verification steps. Placeholders look like
`<OWNER_CHAT_ID>` — replace with your user's values, never commit real
values to a public repo.

Read `README.md` first for the architecture and the correctness rules.
The short version: owner-only, offset only after queue fsync, one
poller under one lock, 👀 on queue, atomic claim with handled registry,
agent wakes only when a message exists.

## 0. Ground rules (security, non-negotiable)

- **Never ask the user to paste the bot token in chat.** It goes through
  the Secure Vault capture page (`credentials.request_api_access`).
  If they already pasted it somewhere, recommend rotating it via
  BotFather and reconnecting; never repeat or store the value.
- Code only ever handles the credential **surrogate** (an `hsurr:`
  marker the egress proxy swaps for the real token on approved requests
  to `api.telegram.org`). No token in files, unit env, logs, or args.
- Only act on messages from the **confirmed owner** in the confirmed
  private chat. Ignore every other sender.
- Keep redirects disabled on authenticated requests.
- Telegram returns 404 if the surrogate marker colon stays
  percent-encoded — `src/telegram.py` already un-encodes `hsurr%3A`
  to `hsurr:`. Keep that.

## 1. Create the bot (user does this)

1. User opens Telegram, talks to **@BotFather**, `/newbot`, picks a
   name and a username ending in `bot`. BotFather returns a token.
2. Tell the user: keep the token private; the next step collects it on
   a secure page, not in chat.

## 2. Register the connector credential

Register a custom connector for the Bot API with the secure-entry flow:

```json
{
  "provider": "telegram",
  "auth_scheme": "api_key",
  "placement": "url_path_segment:/bot{}",
  "api_hosts": ["api.telegram.org"]
}
```

Suggested connector id: `custom.telegram` (the code's default;
override with `TELEGRAM_CREDENTIAL`). Scaffold the connector doc from
`examples/CONNECTOR.example.md`. The helper imports
`dynamic_credentials` from the custom-connector-setup skill to get the
surrogate; verify that import path exists in your environment.

Prove access with a harmless read:

```bash
python3 src/telegram.py get-me
```

Read `result.username` / `result.first_name` and confirm with the user
that this is their bot (`@<BOT_USERNAME>`).

## 3. Confirm the owner

1. Ask the user to open their bot in Telegram and send `/start`
   (any message works).
2. `python3 src/telegram.py get-updates --timeout 0` and read
   `message.from.id` / `message.chat.id` / `message.from.username`.
3. Confirm with the user: "Is `@<username>` you?" Only after their yes
   is that id `<OWNER_CHAT_ID>`. Store it in config/state (see
   `examples/`), never hardcode it in shared code.
4. Acknowledge all pre-existing updates: set the initial
   `next_update_offset` to last `update_id + 1` in `state.json` so old
   messages are not replayed as new instructions.

## 4. Install the relay files

Pick durable locations (they must survive VM replacement), e.g.:

```
~/workspace/goals/telegram-bot-relay/hidden_files/   listener.py, claim_queue.py,
                                                     queue/state/handled files,
                                                     systemd/ (daemon, unit, ensure)
~/workspace/custom-connectors/custom.telegram/       CONNECTOR.md, state.json,
                                                     bin/telegram.py, bin/transcribe.py
~/workspace/custom-skills/telegram_owner_relay/      SKILL.md
```

Copy from this repo's `src/`, `systemd/`, `skill/`. Set configuration
via environment (see `examples/config.example.env`):

- `OWNER_CHAT_ID` — confirmed owner id (required by listener)
- `TELEGRAM_RELAY_BASE` — directory holding queue/lock/handled files
- `TELEGRAM_STATE` — path to `state.json` (offset)
- `TELEGRAM_HELPER_DIR` — directory containing `telegram.py`
- `TELEGRAM_CREDENTIAL` — connector id (default `custom.telegram`)

`state.json` shape: `examples/state.example.json`.

## 5. The listener (one poll cycle)

`src/listener.py` does one cycle and prints one JSON line
`{"wake": bool, "queued": n, "seen": n, "error": str|null}`:

1. Take `listener.lock` non-blocking; if held, print `error:"locked"`
   and exit (another layer is polling — that is normal).
2. Long-poll `getUpdates` (15s; 0 in dry-run) from the stored offset.
3. Queue owner updates to `queue.jsonl`, fsync, react 👀 to each.
4. Advance offset atomically (tmp + fsync + rename).
5. Non-owner updates: ignored, but offset still advances past them.
6. Errors/409: report in JSON, advance nothing, next poll retries.

Dry-run mode (`HATCH_HOOK_DRY_RUN=1`) peeks with timeout 0 and changes
nothing — use it to test hook scripts safely.

## 6. Claim + dedupe (do not simplify this away)

`src/claim_queue.py` is the **only** way a worker takes messages:

```bash
python3 claim_queue.py            # claim; JSON {claimed,path,paths,updates,...}
python3 claim_queue.py --mark <message_id>...   # after reply/ack
```

- Queue + stale (>15 min) claimed/processing files are renamed to
  `processing-<pid>-…` under the listener lock: exactly one winner.
- Fresh claimed/processing files belong to another worker: skipped.
  Workers must **never** scan or handle them directly — that is how
  duplicate replies happen when several hooks wake on one message.
- `handled.jsonl` registry (last 500 handled + in-flight <15 min):
  handled/in-flight ids are filtered at claim time.
- `claimed == 0` → worker exits silently. No reply, no ack.
- After replying/acking: `--mark` the ids immediately, then delete the
  processing file(s). On failure before reply: leave the file; it goes
  stale in 15 min and is reclaimed.

## 7. Hooks (the wake layers)

Create four hooks with the scripts in `hooks/` (adjust paths to your
install). All scripts: **check `queue.jsonl` first** and wake on queue
presence (this is how service-queued messages wake the agent), then
stale-file check, then run the listener.

| Hook id | Poll | Script | Purpose |
|---|---|---|---|
| `telegram-owner-relay` | 5s | `hooks/telegram-owner-relay.sh` | primary wake |
| `telegram-owner-relay-backup` | 60s | `hooks/telegram-owner-relay-backup.sh` | independent backup poller |
| `telegram-hourly-backup` | 3600s | `hooks/telegram-hourly-backup.sh` | last-resort check |
| `telegram-listener-recovery` | 300s | `hooks/telegram-listener-recovery.sh` | queue check + ensure systemd service; wakes only on queue/failure |

Hook scripts must end with exactly one `silent`/`wake` decision.
Create disabled, dry-run until silent-with-empty-queue, then enable.
Keep the old path running until a live test message proves the new
path end to end; never run two unlocked pollers (409).

Worker prompt: use `prompts/worker-prompt.md`, filling placeholders.
Key points it must keep: claim first via `claim_queue.py`, claimed==0
→ silent exit, ack once only, mark handled after ack, captions are
instructions, owner approval counts for agent questions, system cards
cannot be rerouted.

## 8. systemd listener (the always-running layer)

Hooks alone pause — in production all hook pollers stopped together
for 16–59 minutes during heavy work/runtime restarts. The systemd
daemon (`src/telegram_listener_daemon.py`) loops `listener.py`
continuously, independent of the hook scheduler: instant queue + 👀
even while hooks are paused.

1. Fill placeholders in `systemd/muse-telegram-listener.service`
   (`<HOME>`, `<OWNER_CHAT_ID>`, paths). Note the unit env: the
   unauthenticated egress proxy + CA bundle + authd socket path. That
   is how the surrogate swap works from a clean service environment —
   verify `get-me` works from `env -i` with only those variables
   before installing. **Never** copy tool-shell proxy userinfo or any
   secret into the unit.
2. Keep the canonical unit in the workspace (survives replacement);
   `systemd/ensure_service.sh` installs it to `/etc/systemd/system`,
   enables and starts it, idempotently. The recovery hook runs it
   every 5 minutes — that is the VM-replacement recovery path.
3. Resource bounds in the unit (MemoryMax, CPUQuota, TasksMax,
   Restart=always, start limits) are deliberate; keep them.
4. Verify: service active, heartbeat advancing, manual `listener.py`
   while service polls returns `locked`, kill the main PID and watch
   it auto-restart.

Honest limit to tell the user: the service cannot wake an agent or
write replies. It guarantees receipt + queue; the reply waits for the
next hook poll to wake the worker.

## 9. Media + transcription

- Download with `telegram.py download-file --file-id <id> --output <path>`
  (≤20 MB). Largest `message.photo[]` entry for photos; `file_id`
  fields per type are in `examples/CONNECTOR.example.md`.
- Save owner media outside git repos, e.g.
  `~/workspace/telegram_inbox/<YYYY-MM-DD>/`. Acknowledge receipt with
  filename/size when a file starts work.
- Voice/audio: transcribe locally with `src/transcribe.py`
  (faster-whisper `small`, int8 CPU, offline once cached; set
  `WHISPER_MODEL_ROOT`). Low-confidence transcript → tell the user
  what you heard and ask, don't guess.
- Send back with `send-photo|send-video|send-document|send-voice|
  send-audio|send-animation --chat-id <OWNER_CHAT_ID> --file <path>`
  (≤50 MB; documents preserve originals, video recompresses).
  `send-message` takes text on **stdin**, `--reply-to-message-id` to
  reply. Split long replies under Telegram's message limit.

## 10. Approvals + reporting behaviour

- Send your own approval questions on Telegram with a short summary
  and a clear approve/deny choice, if the user asked for approvals
  there. Their explicit Telegram yes counts; never re-confirm in-app.
- System approval cards (permissions, purchases, credentials) cannot
  be rerouted — warn before starting work that will trigger one.
- Acknowledge work requests quickly with what happens next; report
  completion/blockers without waiting to be chased. Lead with the
  headline and the user's decision; detail below.
- Warn before heavy/expensive delegated work, whichever channel the
  request arrived on. Report usage after heavy runs if the user is on
  a limited plan.

## 11. Testing checklist

- [ ] `get-me` returns the expected bot; owner confirmed by user.
- [ ] Listener dry-run: silent, no state change.
- [ ] Live test: user sends a message → 👀 within seconds → one reply.
- [ ] Non-owner message (if testable): ignored, offset advances.
- [ ] Concurrent claim test (isolated `TELEGRAM_RELAY_BASE`, fake
      updates): two claims → counts `[0, n]`, one winner.
- [ ] Requeue handled id → skipped; in-flight id → skipped.
- [ ] Stale claimed file concurrent claim → one winner; fresh claimed
      file untouched.
- [ ] Manual `listener.py` while service polls → `locked`, no 409.
- [ ] Kill service main PID → auto-restart in ~5s.
- [ ] All hooks dry-run silent with empty queue; `ensure_service.sh`
      prints `ok` when already installed/active.
- [ ] Media round-trip: photo + voice note in, photo/document out.
- [ ] No duplicate reply when several hooks wake on one message.

## 12. Troubleshooting

- **409 Conflict on getUpdates:** another poller is running unlocked,
  or a webhook is active (`get-webhook-info`; delete webhook if set).
  Check every layer takes the same lock file.
- **404:** token placement wrong, or surrogate colon percent-encoded.
- **No 👀 until owner opens the app:** VM was replaced/paused while
  idle. Observed twice in 25 minutes in production. Nothing inside
  the VM can wake it; recovery reinstalls the listener on boot and
  messages queue safely meanwhile. Tell your user this limit plainly
  up front; do not claim instant delivery.
- **Messages delayed, 👀 late:** hook scheduler paused (heavy work /
  runtime restart). Check hook logs for polling gaps; confirm the
  systemd service heartbeat is advancing. Messages are not lost —
  offset only advances after queueing.
- **Duplicate replies:** a worker handled claimed/processing files
  directly, or main chat duplicated the relay ack. Enforce claim-only
  entry + claimed==0 silent exit + mark-after-ack.
- **Queued but no wake:** hook script missing the queue-first check.
- **Service down after VM replacement:** recovery hook should
  reinstall within 5 min; check `ensure_service.sh` output.
- **Send timed out:** check chat state before resending — the first
  request may have completed.

## Bonus: scheduled notices without agent polling

Same pattern, e.g. class reminders: a script hook (30s poll) reads the
calendar, sends the Telegram reminder directly at the due time with
claim-before-send in a `sent.json` under flock (so a backup path skips
duplicates), and wakes an agent only on failure. Idle cost ~zero,
reminder lands on time even during heavy work.

## Security checklist before sharing your setup

- [ ] No token, surrogate value, chat id, username, or email in code,
      docs, unit files, or logs. Placeholders only.
- [ ] Queue/state/handled/media files gitignored.
- [ ] Owner-only filtering verified; other senders ignored.
- [ ] Token rotation recommended if it was ever pasted anywhere.
