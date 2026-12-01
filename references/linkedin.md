# LinkedIn

The user's own LinkedIn account in their own browser (Claude in Chrome, with their sign-in). Open one LinkedIn tab, close it at the end of the tick.

## Safety (core, campaigns may only lower these)

- Per day: at most 20 connection requests, 30 messages, 25 name searches or profile views. Per tick: at most 3 requests, 3 messages, 5 searches. `campaign.py check` prints what is left (`linkedin`).
- Per 7 days: at most 80 connection requests. More than 50 of the user's invitations pending → no new requests this tick.
- Only during the profile's daytime hours (`daytime: true` in the check). At night skip LinkedIn entirely, reading included.
- Pace: one action, then a random 2 to 5 minutes. Vary the order (search, view, connect) instead of firing in bursts.
- Real clicks and typing only. Never `fetch` or XHR against LinkedIn, never scripted bulk actions, never more than one LinkedIn tab, never withdraw invitations in bulk.
- Never send the same text twice in a row to two people at the same company.
- A request not accepted after 14 days stays pending. Don't resend it.
- CAPTCHA, "unusual activity", identity check, restriction notice, search limit or weekly invitation limit → platform warning procedure in SKILL.md.

## Find a profile

No LinkedIn URL on record: search the person's name (add the company if the name is common), open the profile and check that the current company matches the ledger. Then `ledger.py set-person <id> linkedin_url=<url>`. No confident match, or a different current company → don't send, note it in the journal. Every search is logged as `ledger.py touch <id> linkedin search done`.

## Connect

Open the profile, "Connect", "Add a note" when a `connect_note` was rendered, paste it, check the counter (200 characters unless the dialog shows more), "Send". Log `ledger.py touch <id> linkedin connect sent --text "<note>"`.

## New accepts

My Network → Connections, sorted "Recently added". Everyone in the ledger who appears there without a `linkedin connect accepted` touch gets one now. Then the message step sends their first message in the same tick.

## Message

Open the conversation from the profile ("Message"). Type the rendered text; type line breaks with Shift+Enter. Send, then check the message shows in the thread. Log `ledger.py touch <id> linkedin message sent --text "<text>" --variant <variant>`.

## Read replies

linkedin.com/messaging, newest first. Read every thread whose newest message is not from the user. Reading does not count toward the caps.
