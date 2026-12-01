"""Contact, platform-safety and message rules as pure functions. Person-specific values come from profile.md."""
import difflib, hashlib, re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

MAX_MESSAGES = 3
MAX_PER_COMPANY = 5
COLD_WAIT_HOURS = 48
MESSAGE_KINDS = ('meet', 'message')  # touch kinds, not validator channels; connect notes are not counted as messages


def can_message(conn, person_id):
    p = conn.execute('select do_not_contact from people where id=?', (person_id,)).fetchone()
    if p is None: return (False, 'unknown person')
    if p['do_not_contact']: return (False, 'do not contact')
    if conn.execute("select 1 from touches where person_id=? and kind='reply'", (person_id,)).fetchone():
        return (False, 'replied')
    q = 'select count(*) n from touches where person_id=? and status=\'sent\' and kind in (%s)' % ','.join('?' * len(MESSAGE_KINDS))
    if conn.execute(q, (person_id, *MESSAGE_KINDS)).fetchone()['n'] >= MAX_MESSAGES:
        return (False, 'message cap reached')
    return (True, '')


def company_slots_left(conn, company_id):
    n = conn.execute('select count(distinct p.id) n from people p join touches t on t.person_id=p.id '
                     "where p.company_id=? and t.kind!='search' and t.status!='dry_run'", (company_id,)).fetchone()['n']
    return max(0, MAX_PER_COMPANY - n)


def company_free_for_cold(conn, company_id, now_iso, wait_hours=COLD_WAIT_HOURS):
    """One open cold contact per company: the next person only after `wait_hours` without a reply,
    and never while someone at the company has replied."""
    if conn.execute("select 1 from touches t join people p on p.id=t.person_id "
                    "where p.company_id=? and t.kind='reply'", (company_id,)).fetchone():
        return False
    q = ("select max(t.created_at) last from touches t join people p on p.id=t.person_id "
         "where p.company_id=? and t.status='sent' and t.kind in (%s)" % ','.join('?' * len(MESSAGE_KINDS)))
    last = conn.execute(q, (company_id, *MESSAGE_KINDS)).fetchone()['last']
    if not last:
        return True
    return datetime.fromisoformat(now_iso) - datetime.fromisoformat(last) >= timedelta(hours=wait_hours)


_DM = re.compile(r'\b(ceo|cto|coo|cmo|cro|cfo|cpo|cco|chief|founder|co-founder|cofounder|(?<!product )owner|(?<!strategic )partner|president|'
                 r'managing director|geschäftsführer|geschäftsführerin|gründer|gründerin|inhaber|'
                 r'vp|vice president|head of|director|leiter|leiterin)\b', re.I)


def is_decision_maker(role):
    """Founders, C-level, owners/partners, VPs, heads and directors. Campaigns may narrow this with their roles."""
    return bool(role and _DM.search(role))


def formality_for(language, career_start_year):
    if language != 'de': return 'en'
    return 'sie' if career_start_year and career_start_year < 1998 else 'du'


def assign_variant(person_id, variants):
    h = int(hashlib.sha256(str(person_id).encode()).hexdigest(), 16)
    return variants[h % len(variants)]


# --- platform safety ----------------------------------------------------------
# core defaults; a campaign may lower them, never raise (campaign.py enforces that)
LINKEDIN_CAPS = {'requests_per_day': 20, 'messages_per_day': 30, 'searches_per_day': 25,
                 'requests_per_tick': 3, 'messages_per_tick': 3, 'searches_per_tick': 5,
                 'requests_per_week': 80, 'max_pending': 50}


def _hours(spec):
    """'08-22' -> {8, ..., 21}: start inclusive, end exclusive, may wrap midnight."""
    a, b = (int(x) for x in spec.split('-'))
    return {h % 24 for h in range(a, b if b > a else b + 24)}


def in_daytime(profile, now=None):
    """Platform actions only within the profile's daytime hours, in its timezone."""
    now = now or datetime.now(timezone.utc)
    return now.astimezone(ZoneInfo(profile['timezone'])).hour in _hours(profile.get('daytime_hours', '08-22'))


def linkedin_budget(conn, caps, profile, now=None):
    """What is left today (profile timezone) and this week, counted over all campaigns."""
    now = now or datetime.now(timezone.utc)
    tz = ZoneInfo(profile['timezone'])
    day_start = now.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    week_start = now - timedelta(days=7)
    count = lambda kind, since: conn.execute(
        "select count(*) from touches where channel='linkedin' and kind=? and status in ('sent','done') "
        "and datetime(created_at) >= datetime(?)", (kind, since.isoformat())).fetchone()[0]
    return {'requests_today': max(0, caps['requests_per_day'] - count('connect', day_start)),
            'messages_today': max(0, caps['messages_per_day'] - count('message', day_start)),
            'searches_today': max(0, caps['searches_per_day'] - count('search', day_start)),
            'requests_week': max(0, caps['requests_per_week'] - count('connect', week_start)),
            'per_tick': {k: caps[k] for k in ('requests_per_tick', 'messages_per_tick', 'searches_per_tick')},
            'max_pending': caps['max_pending']}


# --- templates ----------------------------------------------------------------
PLACEHOLDER = re.compile(r'\{([A-Za-z_]\w*)\}')


def placeholders(text):
    return PLACEHOLDER.findall(text)


def template_values(person, company, fields, profile, register=None):
    """Built-in placeholder values, then company fields, then person fields (person wins).
    `{title}` (salutation such as "Frau Dr.") has no built-in value: a person field fills it."""
    parts = (person.get('name') or '').split()
    host = company.get('host') or ''
    values = {'first': parts[0] if parts else None, 'last': parts[-1] if len(parts) > 1 else None,
              'role': person.get('role'), 'Company': company.get('name'),
              'site': None if host.startswith('unknown-') else host or None,
              'sender_first': profile.get('sender_first'),
              'sign_off': profile.get(f'sign_off_{register}') or profile.get('sign_off')}
    values.update({k: v for k, v in fields.get('company', {}).items()})
    values.update({k: v for k, v in fields.get('person', {}).items()})
    return values


def render(text, values):
    """Fill every {placeholder}; None if any has no value, so the template is not sent."""
    if any(not values.get(k) for k in placeholders(text)):
        return None
    return PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), text)


def choose_template(primary, templates, values, reachable_since=None, now=None):
    """Render `primary`; once it has been unfillable for longer than its `fallback_after` hours since the person
    became reachable, render its fallback instead. Returns (template, text) or (None, None)."""
    text = render(primary['text'], values)
    if text is not None:
        return primary, text
    fb = primary.get('fallback')
    if not fb or reachable_since is None:
        return None, None
    now = now or datetime.now(timezone.utc)
    if now - datetime.fromisoformat(reachable_since) < timedelta(hours=float(primary.get('fallback_after') or 0)):
        return None, None
    fallback = next((t for t in templates if t['name'] == fb and t.get('register') == primary.get('register')
                     and t.get('variant') in (None, primary.get('variant'))), None) \
        or next((t for t in templates if t['name'] == fb), None)
    if fallback is None:
        return None, None
    text = render(fallback['text'], values)
    return (fallback, text) if text is not None else (None, None)


# --- outgoing message validation -----------------------------------------------
CHAR_LIMITS = {'linkedin_note': 200, 'linkedin_message': 8000}  # core channels; campaign recipes add their own
_REFERRAL = re.compile(r'referred me|recommended (?:you|me)|empfohlen|meinte,? ich soll|hat mich an dich verwiesen', re.I)
_GREETING = re.compile(r'^\s*(?:hey|hi|hallo|moin|servus|hello|dear|liebe[r]?)\s+([^\s,!]+)', re.I)
_LEGAL = {'plc', 'gmbh', 'ltd', 'sa', 'spa', 'ag', 'inc', 'llc', 'bv', 'srl', 'ug', 'co', 'kg'}
_DOMAIN = re.compile(r'^[\w-]+(\.[\w-]+)*\.[a-z]{2,}$', re.I)


def _words(text):
    return re.findall(r"[\wÀ-ÿ&'.-]+", text)


def _norm(w):
    return re.sub(r'[^0-9a-zà-ÿ&]', '', w.lower())


def _company_misspelled(text, company_name):
    """True if some run of words in the text looks like the company name but isn't spelled the same.
    Domains (wattfootprint.com) and legal forms (PLC, GmbH) are ignored."""
    target = [_norm(w) for w in company_name.split() if _norm(w) and _norm(w) not in _LEGAL]
    if not target:
        return False
    tokens = [_norm(w) for w in _words(re.sub(r'https?://\S+', ' ', text))
              if not _DOMAIN.match(w.strip('.,'))]
    tokens = [t for t in tokens if t]
    n, want = len(target), ' '.join(target)
    for i in range(len(tokens) - n + 1):
        got = ' '.join(tokens[i:i + n])
        if got == want or len(got) < 4:
            continue
        if difflib.SequenceMatcher(None, got, want).ratio() >= 0.8:
            return True
    return False


def validate_message(text, *, channel, person_name, company_name, brands=(), char_limits=None, referral_recorded=False):
    """Return a list of problems; an empty list means the message may be sent.
    `brands`: exact spellings from the profile; `char_limits`: core limits merged with the campaign's recipes."""
    errors = []
    limit = (char_limits or CHAR_LIMITS).get(channel)
    if limit and len(text) > limit:
        errors.append(f'too long for {channel} ({len(text)} > {limit})')
    left = placeholders(text)
    if left:
        errors.append(f'unfilled placeholder: {", ".join(left)}')
    parts = person_name.split() if person_name else []
    formal = re.match(r'^\s*(?:hallo|guten tag|sehr geehrte[r]?)\s+(?:herr|frau)\s+(?:dr\.\s+|prof\.\s+)*([^\s,!]+)', text, re.I)
    g = _GREETING.match(text)
    if parts and formal:
        if formal.group(1) != parts[-1]:
            errors.append(f'last name misspelled (expected {parts[-1]})')
    elif parts and g and g.group(1) != parts[0]:
        errors.append(f'first name misspelled (expected {parts[0]})')
    if company_name and _company_misspelled(text, company_name):
        errors.append(f'company name misspelled (expected {company_name})')
    if not referral_recorded and _REFERRAL.search(text):
        errors.append('referral claim without a recorded referral')
    prose = re.sub(r'https?://\S+', ' ', text)
    for brand in brands:
        if any(m != brand for m in re.findall(rf'\b{re.escape(brand)}\b', prose, re.I)):
            errors.append(f'brand must be spelled {brand}')
    return errors
