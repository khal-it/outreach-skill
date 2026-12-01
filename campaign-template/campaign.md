---
name: my-campaign
goal: book 15-minute calls with heads of marketing at B2B SaaS companies
hook: campaign
channels: linkedin
connect: on
message: on
follow_up: on
roles: any
user_steps:
min_interactions: 0
approved:
---

# my-campaign

Copy this folder to `campaigns/<name>/` in your outreach home and set `name` to the folder name.

## Settings (frontmatter above)

- `hook`: `campaign` (one sentence written into the templates), `field` (a user step writes `{hook}` per person) or `none`.
- `channels`: comma list. Core channels are `linkedin` and `email`. Any other channel needs a recipe in `channels/<channel>.md`.
- `connect`, `message`, `follow_up`: `on` or `off`. Guards, directives, inbox and journal always run.
- `roles`: who the connect and message steps may contact, by job title. `any`, `decision_maker` (founders, C-level, owners, partners, VPs, heads, directors) or a case-insensitive pattern such as `\b(cmo|head of (marketing|growth))\b`. Check the finer points under "Who we contact" yourself.
- `user_steps`: comma list of folders in `steps/`, run in this order after the inbox step. A step can't use a core step's name.
- `min_interactions`: the smallest number of sends a tick aims for. `0` means no minimum.
- Lower LinkedIn caps (never higher than the core limits): `linkedin_requests_per_day`, `linkedin_messages_per_day`, `linkedin_searches_per_day`, `linkedin_requests_per_tick`, `linkedin_messages_per_tick`, `linkedin_searches_per_tick`, `linkedin_requests_per_week`, `linkedin_max_pending`.
- `approved`: the date the user approved the templates.

## Who we contact

Roles: Head of Marketing, VP Marketing, CMO, Head of Growth. Founders only at companies without a marketing lead.

At most 5 people per company, the most relevant first.

## Disqualify

Competitors, existing clients, companies under 10 people.

## Sources

LinkedIn search by title and industry. Add every prospect with `ledger.py add-prospect`.
