# Setup

Setup creates what a tick needs in `<home>` (`$OUTREACH_HOME`, default `~/norlin-outreach`): the profile, the voice card and a campaign. Run the parts that are missing, or the one the user asks for.

Ask **one question at a time**, wait for the answer, then ask the next. Suggest a default where there is an obvious one. Write a file only after the user has confirmed its content. Nothing from setup goes into the skill repo.

## 1. Profile

Ask in this order, then show the full `profile.md` and write it after the user confirms:

1. Full name as prospects should see it (`sender_name`), and first name (`sender_first`).
2. Sign-offs per register: English (`sign_off_en`, e.g. "Kind regards, Max"), German du (`sign_off_du`, e.g. "LG Max"), German Sie (`sign_off_sie`, e.g. "LG M. Muster"). Only the languages they write in.
3. Languages they write outreach in (`languages`, e.g. `en, de`).
4. Timezone (`timezone`, an IANA name such as `Europe/Berlin`).
5. Hours for platform actions (`daytime_hours`, default `08-22`) and night hours with the slower tick cadence (`night_hours`, default `23-06`).
6. Email for failure notices (`notification_email`).
7. Brand names and their exact spelling (`brands`, comma list, e.g. `acme`); the validator flags any other capitalisation.
8. Optional: booking link for proposing meetings (`booking_link`).

`voice_card` is set by part 2.

```markdown
---
sender_name: Max Muster
sender_first: Max
sign_off_en: Kind regards, Max
sign_off_du: LG Max
sign_off_sie: LG M. Muster
languages: en, de
timezone: Europe/Berlin
daytime_hours: 08-22
night_hours: 23-06
notification_email: max@example.com
brands: acme
booking_link:
voice_card: voice/max/card.md
---

Anything else the job should know about the sender.
```

Paths in the profile are relative to `<home>`. Without a complete profile every tick journals "setup needed" and sends nothing.

## 2. Voice card

Messages must read like the user wrote them. The card is built from their own writing from **before 2022-11-30** (default cutoff, the user can change it), because text written before AI tools carries their real voice and no AI patterns. Say that in one sentence when you ask for samples.

1. Check that the `unslop` skill is installed (it appears in the skill list). If not, stop and tell the user: "The voice card needs the unslop skill: `npx skills add theclaymethod/unslop -g -a claude-code`, then start setup again."
2. Ask which sources they can give, one at a time:
   - Sent mail through their mail connector (Gmail or Microsoft 365). Search only their sent mail before the cutoff, save the results as a JSON list of `{"from", "date", "text"}` in `<home>/voice/raw/mail.json`.
   - A WhatsApp chat export (`_chat.txt`) of chats with friends or colleagues.
   - The LinkedIn data export (`messages.csv`, from Settings → Data privacy → Get a copy of your data).
   - Texts they paste, saved to `<home>/voice/raw/pasted.txt` with a blank line between texts.
3. Collect the candidates:
   `python3 <skill>/scripts/voice_candidates.py --own-email <address> --own-name "<name as in the exports>" --mail <home>/voice/raw/mail.json --whatsapp <path> --linkedin <path> --text <home>/voice/raw/pasted.txt`
   It keeps only the user's own words, drops quotes, signatures, links and anything sensitive (bank details, tax, insurance, passwords, addresses, phone numbers), and writes a numbered list to `<home>/voice/candidates.md`.
4. If it found nothing before the cutoff but `skipped_newer_than_cutoff` is above 0, ask whether to use the newer samples and warn that the card may then carry AI patterns. Yes → run again with `--allow-after`.
5. Show the numbered list. The user names the numbers to drop. Keep the rest.
6. Build the card with `unslop teach`, run from `<home>` with the approved samples and the voice name `<first name, lowercase>`. It writes `<home>/.unslop/voice/<name>/`. Move that folder to `<home>/voice/<name>/` and set `voice_card: voice/<name>/card.md` in the profile.
7. Check that the samples and the card exist only under `<home>`: `git -C <skill> status --short` must show nothing new.

## 3. Campaign

1. Ask for the campaign's name (lowercase with dashes, e.g. `cold-q1`) and goal (what a success is, e.g. "a booked 15-minute call").
2. **Hook.** Ask how the first message opens, and let the user choose. Never pick one yourself:
   - one sentence for the whole campaign, written into the templates (`hook: campaign`);
   - a hook per person that a user step researches and writes as the field `hook` (`hook: field`). Then ask which user step fills it;
   - no hook (`hook: none`).
3. Target roles, then disqualifiers (competitors, clients, company size, countries).
4. Sources: where new prospects come from (LinkedIn search terms, a list, an event app).
5. Channels: `linkedin`, `email`, or a channel that needs a recipe in `channels/<channel>.md` (write the recipe with the user).
6. Core steps to switch off, if any (`connect`, `message`, `follow_up`), and lower LinkedIn caps, if any.
7. User steps, in order. For each one that doesn't exist yet, write `<home>/steps/<name>/step.md` with the user (format in `references/steps.md`).
8. Templates. Read the voice card first. Draft each template in the user's voice: `connect_note` (or none), `message`, fallbacks with their waiting time where a placeholder may stay empty (e.g. no demo after 12 hours), variants if they want an experiment, one per register they write in. Show one template at a time. The user approves it or says what to change. Redraft until it's approved. A template that isn't approved is never written.
9. Copy `<skill>/campaign-template/` to `<home>/campaigns/<name>/`, fill `campaign.md` with the answers, write the approved templates to `messages.md` with `approved: <today's date>` on each, and set `approved: <today's date>` in `campaign.md`.
10. Run `campaign.py check` with the campaign as active (`<home>/ACTIVE`) and fix whatever it reports. Ask whether this campaign should become the active one now. If not, restore the previous `ACTIVE`.
