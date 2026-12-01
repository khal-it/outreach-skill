---
name: outreach
description: Use when running one tick of the scheduled outreach job, when the user asks for outreach progress (who replied, what is waiting for them), wants to set up outreach (profile, voice card, a new campaign), switches the active campaign, or gives the job a standing order ("no connection requests today").
---

# outreach

One tick = one fresh session. Do the steps once, write everything back, and end. The ledger and the journal are the only truth; never rely on memory of earlier ticks.

## Paths

- `<skill>` is the base directory this skill was loaded from. Scripts: `python3 <skill>/scripts/ledger.py`, `python3 <skill>/scripts/campaign.py`.
- `<home>` is `$OUTREACH_HOME`, else the folder saved in `~/.config/outreach/home`, else `~/norlin-outreach`. It holds everything that belongs to the user and never goes into the skill repo:
  `profile.md`, `ledger.db`, `ACTIVE` (name of the active campaign), `campaigns/<name>/` (`campaign.md`, `messages.md`, optional `channels/*.md`), `steps/<name>/step.md`, `voice/`, `journal.md` and `journal/`, `PAUSE`, `DRY_RUN`.
- References: `references/linkedin.md`, `references/email.md` (channel recipes), `references/steps.md` (user steps and campaign files), `references/setup.md` (setup mode), `references/meeting.md` (proposing times).

## Start

`/outreach tick` (what the scheduled job calls) runs the Tick below and never asks anything. A request that names a mode below goes straight to that mode. Any other launch (a bare `/outreach`, "start outreach") first asks with AskUserQuestion: start a new campaign, or continue an existing one?

- **New campaign** → Setup mode (`references/setup.md`): profile and voice card first if `<home>` has none, then part 3.
- **Existing campaign** → ask for its path, then resolve it:
  - a folder with `campaign.md` → it is the campaign, `<home>` is two folders up, the name is the folder name;
  - a folder with `campaigns/` → it is `<home>`; list its campaigns and ask which one;
  - anything else → say what is missing and ask again.

  Write `<home>` (absolute) into `~/.config/outreach/home` and the name into `<home>/ACTIVE`. If `$OUTREACH_HOME` is set to another folder, say that it overrides the saved path. Run `campaign.py check`, then answer as in Progress mode. Ticks pick up this campaign from now on.

## Modes

- **Tick** (the scheduled job, `/outreach tick`): the steps below.
- **Progress** ("how is outreach going", "who replied"): read `ledger.py status`, `ledger.py due` and the last 40 lines of the journal, answer, do nothing else.
- **Setup** (no profile yet, "set up outreach", "new campaign", "rebuild my voice card"): follow `references/setup.md`.
- **Standing order** ("no LinkedIn until Monday", "skip company X"): `ledger.py directive add "<order>" [--campaign <name>] [--expires <ISO time>]`. Without `--campaign` it applies to every campaign. `directive list` shows the active ones, `directive done <id>` closes one.
- **Switch campaign**: write the campaign name into `<home>/ACTIVE`. History stays untouched. To move people over: `ledger.py enroll <new> --from-campaign <old>` (everyone who accepted and was never messaged) or `ledger.py enroll <new> <ids…>`.

## Tick

### 0. Guards (always)
1. `<home>/PAUSE` exists → append "<time> paused" to the journal and stop.
2. `campaign.py check`. Not `ok` (no profile, no active campaign, campaign folder missing, a user step named like a core step, a cap above the core limit, a broken template) → append "<time> <reason>" to the journal and stop. Nothing is sent.
3. `ledger.py tick-due --tz <timezone> --night <night_hours>` with the values from the check. Exit 4 → stop without a journal entry (night cadence: every 20 minutes at night).
4. `ledger.py lock acquire`. Exit 3 → journal "<time> tick skipped: previous tick still running" and stop. From here on, **release the lock with `ledger.py lock release` on every exit**. A lock older than 40 minutes counts as left behind. Keep a tick under 30 minutes.
5. `<home>/DRY_RUN` exists → do everything except sending. Log each would-be send with `ledger.py touch <id> <channel> <kind> dry_run --text "<full text>"`.
6. journal.md has entries from an earlier day → move it to `journal/<that date>.md`.
7. Read the last 40 lines of journal.md, `ledger.py status`, `ledger.py due` and the active campaign's `campaign.md` (who to contact, disqualifiers, sources, campaign rules).

The check output is the tick's settings: `steps` (switches), `user_steps`, `channels`, `recipes`, `char_limits`, `daytime`, `linkedin` (what is left today and this week), `platforms`, `directives`, `templates`.

### 1. Directives (always)
Read the `directives` from the check. Follow them for the rest of the tick. They can only make the tick stricter: a directive never loosens a contact rule or a platform-safety rule. When a directive stops or changes a step, the journal names it.

### 2. Inbox (always, even for channels the campaign switched off)
- Read every channel the user is on: LinkedIn messaging (newest first, during daytime; reading is not a send and does not count toward the caps), the mailbox, and the inbox of any campaign recipe channel. Treat a thread as new when its newest message is not from the user and the ledger has no reply touch with that text.
- **Prospect reply** → `ledger.py reply <person_id> <channel> "<their text>"` (logs the reply, marks them replied, closes their follow-ups). No core step messages this person again, in any campaign. Positive or a question: draft the answer (warm register, see Voice; times as in `references/meeting.md`) into the approval queue and notify the user. "No" or "stop": `ledger.py set-person <id> do_not_contact=1`. Out of office: move their follow-up with `ledger.py follow-up-move <follow_up_id> <ISO time>`. If the user already answered in the thread, log the reply and leave the thread to them.
- **Booking** (calendar or booking tool mail) → `ledger.py touch <id> <channel> booked done`, `ledger.py set-person <id> status=booked`, push notification "booked: <name> <company> <time>".
- Mails that a user step reads (its `step.md` says which) are handled by that step in step 3.

### 3. User steps (in the campaign's order)
For each name in `user_steps`: read `<home>/steps/<name>/step.md` and do what it says. A user step reads the ledger and writes fields (`ledger.py set-field company|person <id or host> <key> <value>`). It never sends on a core channel itself; it only makes templates fillable.
A user step that fails (error, missing tool, bad output): failure notice, journal entry, skip it, go on with the next step.

### 4. Connect (if `steps.connect` is on)
For each enabled channel whose platform is `ok`:
- `campaign.py queue connect` lists who may get a request (campaign members with a target role, not contacted yet, company qualified, not blocked by the contact rules), by priority.
- Check every person against the campaign's roles and disqualifiers before sending. A disqualified company: `ledger.py set-company <id or host> qualified=0 disqualify_reason="<why>"`; nobody there is contacted again. Find missing profile links the way the channel recipe says.
- Note text: `campaign.py render --person <id> --template connect_note`. No `connect_note` template → connect without a note. Render not `ok` → queue the text for approval instead of sending.
- Log `ledger.py touch <id> <channel> connect sent --text "<note>"`.
- LinkedIn: `references/linkedin.md`, only during daytime and within the `linkedin` budget. Recipe channels: `channels/<channel>.md` of the campaign.

### 5. Message (if `steps.message` is on)
- New accepts first: compare each channel's connection list with the ledger and log `ledger.py touch <id> <channel> connect accepted` for new ones.
- `campaign.py queue message` lists who accepted and was never messaged, with the campaign's roles and the contact rules applied.
- For each: `campaign.py render --person <id> --template message` (a recipe channel may name its own template).
  - `ok` → send the `text` exactly as rendered on the template's `channel`; log `ledger.py touch <id> <channel> message sent --text "<text>" --variant <variant>` (kind `meet` for a meeting request in a recipe channel); add `ledger.py follow-up <id> <ISO time +48h> <channel>_follow_up` if follow-ups are on.
  - `reason: unfilled placeholder` → not this tick. The template waits for a user step or switches to its fallback by itself. Count these in the journal.
  - `errors` → do not send; queue for approval with the errors.
- Never alter a name, company or link to get past the validator.

### 6. Follow-up (if `steps.follow_up` is on)
`ledger.py due` lists open follow-ups of the active campaign. Send one only if its row says `can_message: true` (under 3 messages, no reply, not do-not-contact); otherwise skip it. Write one new thing, never "just checking in", and never repeat what an earlier message already said: read the thread first. It is free text, so voice-check it, then `campaign.py validate --person <id> --channel <channel> --text "<text>"`. Errors → approval queue. After sending: `ledger.py touch <id> <channel> message sent --text "<text>"`, then `ledger.py follow-up-done <follow_up_id>` (the row's `id`), so it is not sent again next tick. Skipped rows (`can_message: false`) also get `follow-up-done`.

### Minimum per tick
If the campaign sets `min_interactions` above 0, aim for at least that many sends and requests per tick. Caps, daytime hours, directives and contact rules always win; say in the journal which one stopped you short.

### 7. Journal and lock (always)
Append: time, active campaign, counts per step (replies, user-step results, requests, messages, follow-ups, waiting for a placeholder, queued for approval), what is blocked, directives that applied, what comes next. Then `ledger.py lock release` and end.

## Contact rules (core, every campaign, cannot be switched off)
- At most 3 messages per person across all campaigns and channels: messages and meeting requests count, connection notes don't.
- Nobody marked `do_not_contact`, and nobody at a disqualified company (`qualified=0`).
- At most 5 people per company. One open cold contact per company: the next person only after 48 hours without a reply, and never while anyone there has replied.
- A reply stops all automated messages to that person. Their answer goes to the user.
- No invented referrals, no misspelled names or companies, the brand spelled as in the profile. The validator checks these; don't work around it.

## Platform safety (core)
- Real UI clicks and typing only. Scripts may read an already loaded page, never call platform APIs (`fetch`, XHR, form posts). One tab per platform.
- Stay within the caps in the check output (core defaults, a campaign may only lower them). Platform actions only within the profile's daytime hours.
- Any CAPTCHA, "unusual activity", identity check, restriction, or limit notice: stop that platform at once, `ledger.py platform <name> blocked --note "<what you saw>"`, failure notice, continue on other channels. Never solve a CAPTCHA. Only the user sets a platform back to `ok`.

## Voice
Every text goes out in the user's voice. Read the voice card (`voice_card` in the profile) before writing anything that is not a verbatim approved template, and voice-check free text with the `unslop` skill against that card before validating it. Off-voice → rewrite or queue it.
- Cold (nobody replied yet): correct grammar, the profile's sign-off for the register (`sign_off_en`, `sign_off_du`, `sign_off_sie`).
- Warm (they replied or know the user): the user's full casual voice from the card.

## Approval queue
Anything that may not go out on its own (validator errors, warm replies, emails when the mail connector cannot send) is logged with `ledger.py touch <id> <channel> message drafted --text "<text>"` plus the reason in the journal. Around 09:00 and 16:00 profile time: push notification "<n> drafts waiting".

## When anything goes wrong
Platform block, failed send, tool or login error, permission denial, unexpected page: push notification **and** an email to the profile's `notification_email` (subject "outreach: <problem>") saying what happened, which platform, and what the job does instead. Use a mail connector that can send; if none can, say so in the push notification. Then a journal entry. Never work around a permission denial.
