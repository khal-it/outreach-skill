"""Collect candidate voice samples (the user's own messages) for `unslop teach`.
Sources: mail JSON from any connector (--mail: list of {from, date, text}; --gmail: Gmail search_threads dumps),
WhatsApp _chat.txt exports, the LinkedIn data export's messages.csv, and pasted text files.
Only the user's own words from before --before (default 2022-11-30, before AI writing tools) are kept.
Output: a numbered Markdown list for the user to approve, in OUTREACH_HOME/voice/. Nothing leaves the machine."""
import argparse, csv, html, json, os, re, sys
from email.utils import parseaddr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ledger

DEFAULT_BEFORE = '2022-11-30'
SENSITIVE = re.compile(r'IBAN|BIC\b|\b[A-Z]{2}\d{2}(?:\s?\d{4}){3,}|Steuer|Finanzamt|Umsatzsteuer|tax\b|Krankenvers|Versicherung|insurance|'
                       r'Schadenfall|Bankverbindung|bank details|Passwort|password|Rechnung|invoice|Kontonummer|account number|'
                       r'Adresse|Anschrift|address|Straße|Str\.\s|Tel\.|phone|\+\d{2}\s?\d|\b0\d{3}[\s/-]?\d{5,}', re.I)
QUOTE = re.compile(r'(?:\s(?:On|Am) \d{1,2}\.? \w+\.? \d{4},? (?:at|um) .*|\s&gt;.*|\s>.*|\sVon: .*|\sFrom: .*|\sSent from my \w+.*|'
                   r'\sVon meinem \w+ gesendet.*|\sBegin forwarded message.*|\s-- \s.*)$', re.S)


def iso_date(s):
    """'2021-05-04 10:22 UTC', '04.05.21, 10:22', '5/4/21, 10:22 AM' -> '2021-05-04' (None if unknown)."""
    s = s or ''
    m = re.search(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m: return '-'.join(m.groups())
    m = re.search(r'(\d{1,2})\.(\d{1,2})\.(\d{2,4})', s)
    if m: d, mo, y = m.groups()
    else:
        m = re.search(r'(\d{1,2})/(\d{1,2})/(\d{2,4})', s)  # US exports put the month first
        if not m: return None
        mo, d, y = m.groups()
    y = int(y) + 2000 if len(y) == 2 else int(y)
    return f'{y:04d}-{int(mo):02d}-{int(d):02d}'


def clean(text, own_names=()):
    t = html.unescape(text or '')
    t = QUOTE.sub('', t)
    for name in (n for n in own_names if ' ' in n):  # a signature starts with the user's full name
        t = re.sub(rf'\s{re.escape(name)}\s+\S.*$', '', t, flags=re.S)
    return re.sub(r'\s+', ' ', t).strip()


def keep(t):
    return 25 <= len(t) <= 400 and not SENSITIVE.search(t) and 'http' not in t and 'www.' not in t


def from_mail(path, own_emails):
    for m in json.load(open(path, encoding='utf-8')):
        if parseaddr(m.get('from') or '')[1].lower() in own_emails:
            yield ('mail', iso_date(m.get('date')), m.get('text') or '')


def from_gmail(path, own_emails):
    for th in json.load(open(path, encoding='utf-8')).get('threads', []):
        for m in th.get('messages', []):
            if (m.get('sender') or '').lower() in own_emails and 'SENT' in m.get('labelIds', []):
                yield ('gmail', iso_date(m.get('date')), m.get('snippet') or '')


def from_whatsapp(path, own_names):
    cur = None
    for line in open(path, encoding='utf-8'):
        line = line.replace('‎', '').rstrip('\n')
        m = re.match(r'^\[([^\]]+)\] ([^:]+): (.*)$', line) or re.match(r'^(\d[\d./]+, [\d:]+(?: [AP]M)?) - ([^:]+): (.*)$', line)
        if m:
            if cur: yield cur
            cur = ('whatsapp', iso_date(m.group(1)), m.group(3)) if m.group(2).strip() in own_names else None
        elif cur:
            cur = (cur[0], cur[1], cur[2] + ' ' + line)
    if cur: yield cur


def from_linkedin(path, own_names):
    with open(path, newline='', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if (r.get('FROM') or '').strip() in own_names:
                yield ('linkedin', iso_date(r.get('DATE')), r.get('CONTENT') or '')


def from_text(path):
    for chunk in re.split(r'\n\s*\n', open(path, encoding='utf-8').read()):
        yield ('pasted', None, chunk)


def collect(*, own_emails=(), own_names=(), before=DEFAULT_BEFORE, allow_after=False, mail=(), gmail=(), whatsapp=(),
            linkedin=(), text=(), max_per_chat_source=30):
    """Returns (samples, skipped_newer). Undated pasted text is kept: the user vouches for it."""
    own_emails = {e.lower() for e in own_emails}
    own_names = set(own_names) | {'Du', 'You'}  # WhatsApp names the exporting user "Du"/"You"
    raw = []
    for p in mail: raw += list(from_mail(p, own_emails))
    for p in gmail: raw += list(from_gmail(p, own_emails))
    chat = []
    for p in whatsapp: chat += list(from_whatsapp(p, own_names))
    for p in linkedin: chat += list(from_linkedin(p, own_names))
    for p in text: raw += list(from_text(p))
    items, skipped = [], 0
    for src, date, t in raw + chat:
        t = clean(t, own_names)
        if not keep(t) or (src in ('whatsapp', 'linkedin') and len(t) < 60):
            continue
        if date and date >= before and not allow_after:
            skipped += 1; continue
        items.append((src, date, t))
    mail_items = [x for x in items if x[0] not in ('whatsapp', 'linkedin')]
    chat_items = [x for x in items if x[0] in ('whatsapp', 'linkedin')]
    chat_items = chat_items[::max(1, len(chat_items) // max_per_chat_source)][:max_per_chat_source]
    seen, out = set(), []
    for x in mail_items + chat_items:
        if x[2] not in seen:
            seen.add(x[2]); out.append(x)
    return out, skipped


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--own-email', action='append', default=[])
    ap.add_argument('--own-name', action='append', default=[], help='as it appears in WhatsApp and LinkedIn exports')
    ap.add_argument('--before', default=DEFAULT_BEFORE)
    ap.add_argument('--allow-after', action='store_true', help='also keep samples from after --before (voice may carry AI patterns)')
    for src in ('mail', 'gmail', 'whatsapp', 'linkedin', 'text'):
        ap.add_argument(f'--{src}', nargs='*', default=[])
    ap.add_argument('--out', default=None)
    a = ap.parse_args(argv)
    out = a.out or ledger.path('voice', 'candidates.md')
    items, skipped = collect(own_emails=a.own_email, own_names=a.own_name, before=a.before, allow_after=a.allow_after,
                             mail=a.mail, gmail=a.gmail, whatsapp=a.whatsapp, linkedin=a.linkedin, text=a.text)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        f.write('# Voice sample candidates (approve by number)\n\n')
        for n, (src, date, t) in enumerate(items, 1):
            f.write(f'{n}. [{src} {date or "undated"}] {t}\n')
    print(json.dumps({'candidates': len(items), 'skipped_newer_than_cutoff': skipped, 'out': out}))


if __name__ == '__main__':
    main()
