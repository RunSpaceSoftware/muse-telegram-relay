# Telegram Owner Relay

## Treat the bot as the user's channel

- Read the Telegram connector doc when it is not already in context, check its saved owner state before handling relay messages, and act only on messages from the confirmed owner in the confirmed private chat.

- Ignore messages from every other sender or chat.

- Handle every message type the user set the relay up for, including text, photos, video, video notes, voice, audio, documents, animations, stickers, location and contacts, following the connector doc for how each type is downloaded and read.

- Treat a media caption as the user's instruction with the same authority as a text message, and acknowledge receipt with the filename and size when a file starts or continues work.

- Transcribe voice and audio locally through the connector helper, and when the transcript is garbled or low confidence, tell the user what you heard and ask them to confirm instead of guessing.

- Advance the update offset only after a message is fully handled or safely ignored, including messages from other senders, and never advance past an owner message whose reply failed to send.

- Check recent updates or chat state before resending after a failed or timed out send, because the first request may already have completed.

## Keep the relay cheap and fast

- Prefer an event driven relay, such as a long polling listener or hook that wakes the agent only when the owner actually messages, over a scheduled agent run that checks an empty inbox on a timer.

- Never set up frequent polling checks without first stating how many agent runs a day they cause while idle, and choose the longest interval the user accepts when polling is the only option.

- Send scheduled Telegram notices, such as reminders, directly from a script or hook at the due time and wake the agent only when sending fails, instead of waking the agent to check whether a notice is due.

- Align any scheduled check so the message lands at the promised lead time, and state the actual minutes remaining in the message rather than the intended lead time when they differ.

- Keep the old relay path running until a live test message from the owner proves the new path end to end, then remove the old path and confirm no message was lost or answered twice, while keeping the locked backup poller below as a permanent part of the new path.

- Batch messages that arrive together into one wake up, and for a simple text reply skip re-reading connector docs that are already in context, because agent startup dominates the reply delay.

- Assume a single long polling listener can pause for tens of minutes under heavy delegated work or a runtime restart, with owner messages delayed rather than lost, and treat that silence as broken from the user's side even when no message is lost.

- Give an instant visible queue receipt, such as a reaction on the owner's message, as soon as it is queued and before the agent wakes, so the user can tell a queued message from an unseen one, and follow it with the work acknowledgement once the agent handles it.

- Run an independent backup poller on a short interval through the same locked listener and offset as the primary, so a paused primary still delivers and the lock prevents duplicate handling or conflicting pollers.

- Keep each long poll cycle short, and check relay health proactively after heavy delegated runs and before telling the user to expect results on Telegram, instead of waiting for the user to report silence.

- When a polling gap is found, reply to the queued messages first, then report the gap length and that the messages were delayed rather than lost, with the evidence for both.

- Fix receipt and backup delivery rather than re-offering watchdog ping notifications the user has already declined.

- Warn the user before heavy or long delegated work starts, such as parallel agents, repeated video or 3D iterations, or a long browser task, whichever channel the request arrived on, with the expected scale and a cheaper option when one exists.

- Track the cumulative cost of a series of heavy passes in the same day or session, because individually approved passes still add up, and state the running total and a sensible stopping point before starting the next one.

- Report usage after a heavy run without being asked when the user is watching a limited plan, and name what consumed it since the last report.

## Honour approvals given on Telegram

- Send Muse's own approval questions through Telegram when the user has asked for approvals there, with a short summary of exactly what will happen and a clear approve or deny choice.

- Treat an explicit approval or instruction from the confirmed owner on Telegram as the user's decision for Muse's own confirmation questions, such as pushing or merging code, deleting their own things, or choosing between options.

- Never ask the user to re-confirm in the Muse app a decision they already made clearly on Telegram, and carry the exact scope of that decision into the work that follows.

- Ask one clear approve or deny question on Telegram when a request is ambiguous or its consequences are not clear from the message, and proceed only after the reply.

- Report the user's exact decision to the main chat when a relay run cannot complete the consequential work itself, so the work can be carried out there without asking again.

- Acknowledge on Telegram what was approved or denied and what happens next, including anything that still blocks completion.

## Separate system approval cards from Telegram approval

- Tell the user plainly that Muse system approval cards for tool permissions, purchases, payment or credential sharing cannot be rerouted to Telegram or approved from a Telegram reply.

- Warn the user on Telegram before starting approved work that will trigger a system card, and ask whether to proceed now or when they can reach the app if they have said they cannot access it.

- Batch pending items into a single card gated action where possible, instead of starting separate ones one after another.

- Verify the actual remote or account state after a system card times out or is declined, and report whether anything changed before offering a retry.

- Never claim a Telegram yes approved a system card, and never re-ask the underlying decision when only the card tap is still missing.

## Start delegated work and report without being chased

- Acknowledge a work request received on Telegram quickly with what will happen next, and start the work promptly in the main chat or through a delegated agent instead of leaving it queued silently.

- Send a Telegram update when delegated work finishes or hits a blocker, without waiting for the user to ask for status.

- Lead each report with the headline result and any decision the user needs to make, and put the supporting detail below it.

- Distinguish done locally from pushed, queued from started, and approval recorded from system card approved, whenever you report status.

- Split long Telegram replies into plain text messages under the connector limit, send exports as documents so they arrive unmodified, and send previews as photo or video.

- Respect the connector size limits for downloads and uploads, and ask for a shorter, compressed or split file when an incoming file is too large to download.

## Available connectors

- [Telegram](~/workspace/custom-connectors/custom.telegram/CONNECTOR.md) for reading owner messages and media, transcribing voice, and sending text, previews and export files back through the bot.

- [GitHub](/opt/hatch/connectors/github/CONNECTOR.md) for verifying repository state before and after an approved push that a system card may gate.

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- Use a native Muse chat connection instead of a bot relay when the messaging service offers one, because replies are instant and approvals stay in one place.

- Keep consequential work in the main chat and use Telegram only for the decision and the report when a relay run cannot verify the result itself.

- Ask the user to send a file as a document rather than as video when the original quality matters, because video sends are recompressed.
