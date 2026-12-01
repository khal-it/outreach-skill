# outreach

A Claude Code skill that runs your LinkedIn and email outreach in small steps. Each run is one "tick". It handles new replies and sends a few requests and messages. Your data stays on your machine.

## What you need

- Claude Code with Claude in Chrome, signed in to LinkedIn.
- A mail connector (Gmail or Microsoft 365) if you want email or failure notices.
- The `unslop` skill for the voice card: `npx skills add theclaymethod/unslop -g -a claude-code`

## Install

Clone the repo and link it into your skills folder:

```sh
git clone git@github.com:khal-it/outreach-skill.git ~/outreach-skill
ln -s ~/outreach-skill ~/.claude/skills/outreach
```

## Set up

Ask Claude "set up outreach". It asks one question at a time. First it creates your profile and voice card, then your first campaign.

Everything lands in `~/norlin-outreach` (or `$OUTREACH_HOME`). Nothing goes into this repo.

Templates only go out once you approved them. Setup writes the date into each template for you.

## Run it

A bare `/outreach` asks first: start a new campaign, or continue an existing one. For an existing one you give its path (the campaign folder or your outreach folder), and it is saved in `~/.config/outreach/home` for later ticks.

Ask for one tick with `/outreach tick`, or put that on a schedule, for example `/loop /outreach tick`. The schedule has to use `/outreach tick`, since a bare `/outreach` stops to ask. At night the job only runs every 20 minutes.

Start with a dry run. Create an empty `DRY_RUN` file in your outreach folder and the job does everything except sending. Delete the file when the journal looks right.

## Day to day

- "How is outreach going?" or "who replied?" gives you a short status.
- "No LinkedIn until Monday" or "skip company X" becomes a standing order for the job.
- "Switch to campaign cold-q1" changes the active campaign. History stays in the ledger.
- An empty `PAUSE` file in your outreach folder stops every tick until you delete it.

Replies never get an automatic answer. The job drafts one and you approve it.

## Limits

The job never goes above these, whatever a campaign says:

- At most 3 messages per person and 5 people per company.
- After a reply, nobody at that company gets a new cold message.
- LinkedIn: at most 20 connection requests and 30 messages a day, only in your daytime hours.
- Any CAPTCHA or warning stops LinkedIn until you set it back yourself.

## Tests

```sh
cd scripts && python3 -m unittest
```
