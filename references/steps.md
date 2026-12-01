# User steps and campaign files

## User steps

A user step is the user's own addition to the tick: create a demo, find a website, research a hook, enrich a lead. It lives in `<home>/steps/<name>/` and runs only when the active campaign lists it in `user_steps`. Steps run in that order, after the inbox step and before connect.

`step.md` describes the step in plain words:

```markdown
---
name: find-website
writes: company.website
reads_mail: none
caps: 20 lookups per tick
---

# find-website

When: every tick, for campaign members whose company website starts with `unknown-`.
For whom: accepted people first, then the queue by priority.
Do: look the company up (company profile on LinkedIn, then a web search), store it with
`ledger.py set-website <company_id> <url>`. Nothing found after one try → `ledger.py set-person <id> do_not_contact=1` and a journal note.
Done when: the cap is reached or nobody is left.
```

- **Frontmatter**: `name` (the folder name), `writes` (fields it sets), `reads_mail` (subjects it handles in the inbox step, or `none`), `caps` (its own limits).
- **Fields**: a step stores results with `ledger.py set-field company|person <id or host> <key> <value>`. Any field key can be used as a template placeholder, e.g. `{demo_link}` or `{hook}`. `ledger.py get-fields company <host>` reads them back.
- **Scripts**: a step may ship its own scripts in its folder. They find the ledger at `$OUTREACH_HOME/ledger.db` (default `~/norlin-outreach/ledger.db`) and can import the core with `sys.path.insert(0, '<skill>/scripts')`.
- **No sends on core channels**: a step never sends LinkedIn messages, connection requests or emails to prospects. It makes templates fillable; the core steps send under the contact rules.
- **Names**: a step can't be called `guards`, `directives`, `inbox`, `connect`, `message`, `follow_up` or `journal`. The check refuses such a campaign.
- **Failures**: the tick journals and notifies the failure, skips the step and still runs the core steps.

## Campaign files

`<home>/campaigns/<name>/`, created from `<skill>/campaign-template/` by setup:

- `campaign.md`: frontmatter with `name` (= folder name), `goal`, `hook`, `roles`, `channels`, the switches `connect` / `message` / `follow_up` (`on` or `off`), `user_steps`, `min_interactions`, optional lower LinkedIn caps (`linkedin_requests_per_day` and so on), `approved`. Below it, prose for the agent: roles, disqualifiers, sources, anything else about who to contact.
- `messages.md`: the approved templates, one `## <name>` section each, with `channel`, `register`, `variant`, `fallback`, `fallback_after`, `subject`, `approved` lines, a blank line, then the text. Everything after `# Archive` is kept but never sent.
- `channels/<channel>.md` (optional): a recipe for a channel the core doesn't know, for example an event app. Frontmatter `char_limits: meet=350, app_note=200` adds validator limits for its template channels. The prose says how to connect, message and read replies there, and which template names it uses. The contact and safety rules apply unchanged; its messages count toward the 3-message cap.

### Templates and fallbacks

A template goes out only when every placeholder has a value. A template can name a `fallback` and a waiting time `fallback_after` in hours: once the person accepted longer ago than that (without an accept, e.g. cold email: since they were added to the ledger) and the primary still can't be filled, the fallback is used if it can be. Variants of one template share the name; each person keeps their variant for the whole experiment.
