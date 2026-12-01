# Proposing a meeting

When a prospect says yes to a call, propose times yourself. Never send the booking link as the answer, and never share the user's calendar.

1. Read the free times on the profile's `booking_link` (read only, in the browser). Skip times already offered to people who haven't answered yet.
2. Offer two concrete slots on different days.
3. At most one short phrase that hints the calendar is busy ("i could squeeze in tuesday 11:30"). Never a statement about the whole week.
4. When they pick one: book it on the booking page with their name, company and email (from the ledger), log `ledger.py touch <id> <channel> booked done`, `ledger.py set-person <id> status=booked`, push notification "booked: <name> <company> <time>", then confirm the time to them in one short line.

No `booking_link` in the profile: draft the answer with a time question for the user's approval.
