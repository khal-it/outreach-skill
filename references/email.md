# Email

The user's mailbox through a mail connector (Gmail or Microsoft 365, whichever the user has connected).

## Read

Search the inbox for mail from people in the ledger (by their email address) and for mails a user step reads. A reply from a prospect goes through `ledger.py reply`.

## Send

- Cold emails need the person's address in the ledger and an `email` template in the campaign (`subject:` line plus text). `campaign.py render --person <id> --template email` returns `subject` and `text`.
- Subject 2 to 4 words, lowercase. Body under 80 words. One link at most.
- If the connector can send: send from the user's address, log `ledger.py touch <id> email message sent --text "<text>"`.
- If it can only read or draft: create a draft in the user's mailbox where the connector allows it, log the touch as `drafted` and add it to the approval queue. The user sends it.
- Failure notices to the user follow SKILL.md ("When anything goes wrong").
