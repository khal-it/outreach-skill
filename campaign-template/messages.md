# Messages

Templates for this campaign. Each `## name` section has `key: value` lines, a blank line, then the text.
Keys: `channel` (required: `linkedin_note`, `linkedin_message`, `email` or a recipe's channel), `register` (`en`, `du`, `sie`),
`variant` (for an experiment), `fallback` + `fallback_after` (hours), `subject` (email only), `approved` (date).

Core steps use these names: `connect_note` for the connection request note (leave it out to connect without a note),
`message` for the first message after someone accepts, `email` for a cold email.

Placeholders: `{first}`, `{last}`, `{title}` (salutation from a person field, e.g. "Frau Dr."), `{role}`, `{Company}`,
`{site}`, `{sender_first}`, `{sign_off}` and any field a user step writes (e.g. `{hook}`, `{demo_link}`).
A template is only sent when every placeholder has a value.

## connect_note
channel: linkedin_note
register: en
approved:

Hi {first}, i work on website chat for B2B SaaS teams. Would be great to connect. {sign_off}

## message
channel: linkedin_message
register: en
variant: A
approved:

Hi {first}, thanks for connecting. How many visitors on {site} talk to someone before they leave?

Open to a quick 15-minute call this week?

{sign_off}

## message
channel: linkedin_message
register: en
variant: B
approved:

Hi {first}, thanks for connecting. Most visitors on sites like {site} leave without asking anything.

Open to a quick 15-minute call this week?

{sign_off}

# Archive

Templates below this heading are kept for reference and never sent.
