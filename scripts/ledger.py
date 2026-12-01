"""Local outreach ledger. One file per user in OUTREACH_HOME (default ~/norlin-outreach), never in the skill repo."""
import argparse, json, os, re, sqlite3, sys, time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import rules


SAVED_HOME = os.path.expanduser('~/.config/outreach/home')


def home():
    """$OUTREACH_HOME, else the folder saved in SAVED_HOME (set when the user picks an existing campaign), else ~/norlin-outreach."""
    if os.environ.get('OUTREACH_HOME'):
        return os.path.expanduser(os.environ['OUTREACH_HOME'])
    try:
        saved = open(SAVED_HOME).read().strip()
    except OSError:
        saved = ''
    return os.path.expanduser(saved or '~/norlin-outreach')


def path(*parts):
    return os.path.join(home(), *parts)


def active_campaign():
    """Name in OUTREACH_HOME/ACTIVE, or None. A plain file so it is readable before the ledger opens."""
    try:
        return open(path('ACTIVE')).read().strip() or None
    except OSError:
        return None


SCHEMA = """
create table if not exists companies (
  id integer primary key, name text not null, website text, host text unique, qualified integer,
  disqualify_reason text, source text, notes text, created_at text, updated_at text);
create table if not exists people (
  id integer primary key, name text not null, company_id integer references companies(id),
  role text, source text, linkedin_url text, email text, language text, formality text,
  priority integer default 100, status text default 'new', do_not_contact integer default 0,
  variant text, campaign text, notes text, created_at text, updated_at text);
create table if not exists touches (
  id integer primary key, person_id integer references people(id), channel text, kind text,
  status text, text text, variant text, campaign text, created_at text);
create table if not exists follow_ups (
  id integer primary key, person_id integer references people(id), due_at text, action text,
  status text default 'open', campaign text, created_at text);
create table if not exists experiments (
  id integer primary key, name text unique, variable text, variants text, status text, started_at text);
create table if not exists platform_state (
  platform text primary key, status text, note text, updated_at text);
create table if not exists fields (
  entity text not null check (entity in ('company', 'person')), entity_id integer not null,
  key text not null, value text, updated_at text, unique (entity, entity_id, key));
create table if not exists directives (
  id integer primary key, campaign text, text text not null, created_at text, expires_at text,
  status text default 'active');
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def host_of(website):
    w = (website or '').strip().lower()
    for p in ('https://', 'http://'):
        if w.startswith(p): w = w[len(p):]
    w = w.split('/')[0]
    return w[4:] if w.startswith('www.') else w


def connect(db=None):
    db = db or path('ledger.db')
    os.makedirs(os.path.dirname(db), exist_ok=True)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    for table in ('people', 'touches', 'follow_ups'):  # ledgers created before campaigns existed
        if 'campaign' not in {r['name'] for r in conn.execute(f'pragma table_info({table})')}:
            conn.execute(f'alter table {table} add column campaign text')
    return conn


def _set(conn, table, row_id, fields):
    if not fields: return
    cols = ', '.join(f'{k}=?' for k in fields)
    conn.execute(f'update {table} set {cols}, updated_at=? where id=?', (*fields.values(), _now(), row_id))


def upsert_company(conn, name, website, **fields):
    host = host_of(website)
    row = conn.execute('select id from companies where host=?', (host,)).fetchone()
    if row:
        _set(conn, 'companies', row['id'], fields); conn.commit(); return row['id']
    cur = conn.execute('insert into companies (name, website, host, created_at, updated_at) values (?,?,?,?,?)',
                       (name, website, host, _now(), _now()))
    _set(conn, 'companies', cur.lastrowid, fields); conn.commit(); return cur.lastrowid


def upsert_person(conn, name, company_id, **fields):
    row = conn.execute('select id from people where name=? and company_id is ?', (name, company_id)).fetchone()
    if row:
        _set(conn, 'people', row['id'], fields); conn.commit(); return row['id']
    cur = conn.execute('insert into people (name, company_id, campaign, created_at, updated_at) values (?,?,?,?,?)',
                       (name, company_id, active_campaign(), _now(), _now()))
    _set(conn, 'people', cur.lastrowid, fields); conn.commit(); return cur.lastrowid


def enroll(conn, campaign, person_ids):
    """Move people to another campaign; their earlier touches keep the campaign they were written in."""
    conn.executemany('update people set campaign=?, updated_at=? where id=?', [(campaign, _now(), i) for i in person_ids])
    conn.commit()
    return len(person_ids)


def accepted_unmessaged(conn, campaign):
    """People of `campaign` who accepted a connection and never got a message or Meet."""
    return [r['id'] for r in conn.execute("""select p.id from people p where p.campaign=?
        and exists (select 1 from touches t where t.person_id=p.id and t.kind='connect' and t.status='accepted')
        and not exists (select 1 from touches t where t.person_id=p.id and t.kind in ('meet','message') and t.status in ('sent','drafted'))""",
        (campaign,))]


def queue(conn, step, campaign, now_iso=None):
    """Who the connect or message step may contact next in `campaign`, contact rules applied, by priority."""
    now_iso = now_iso or _now()
    if step == 'connect':
        ids = [r['id'] for r in conn.execute("""select p.id from people p join companies c on c.id=p.company_id
            where p.campaign=? and p.status='new' and coalesce(c.qualified,1)=1
              and not exists (select 1 from touches t where t.person_id=p.id and t.kind='connect' and t.status!='dry_run')""", (campaign,))]
    else:
        ids = accepted_unmessaged(conn, campaign)
    out, picked = [], {}
    for r in conn.execute(f"""select p.id, p.name, p.role, p.linkedin_url, p.email, p.formality, p.priority, c.id company_id,
            c.name company, c.host from people p join companies c on c.id=p.company_id
            where p.id in ({','.join('?' * len(ids))}) and coalesce(c.qualified, 1)=1 order by p.priority, p.id""", ids):
        if not rules.can_message(conn, r['id'])[0] or not rules.company_free_for_cold(conn, r['company_id'], now_iso):
            continue
        n = picked.get(r['company_id'], 0)
        if step == 'message' and n:  # one open cold contact per company, also within one tick
            continue
        if step == 'connect' and rules.company_slots_left(conn, r['company_id']) - n <= 0:
            continue
        picked[r['company_id']] = n + 1
        out.append(dict(r))
    return out


TOUCH_KINDS = {'connect', 'meet', 'message', 'reply', 'search', 'booked'}


def log_touch(conn, person_id, channel, kind, status, text=None, variant=None):
    # ticks sometimes passed "reply/received" as the kind, which the rules never matched (2026-11-30)
    if '/' in kind:
        kind, status = kind.split('/', 1)
    if kind == 'accepted':
        kind, status = 'connect', 'accepted'
    if kind not in TOUCH_KINDS:
        raise ValueError(f'unknown touch kind {kind!r}, expected one of {sorted(TOUCH_KINDS)}')
    cur = conn.execute('insert into touches (person_id, channel, kind, status, text, variant, campaign, created_at) '
                       'values (?,?,?,?,?,?,?,?)', (person_id, channel, kind, status, text, variant, active_campaign(), _now()))
    conn.commit(); return cur.lastrowid


def add_follow_up(conn, person_id, due_at, action):
    cur = conn.execute('insert into follow_ups (person_id, due_at, action, campaign, created_at) values (?,?,?,?,?)',
                       (person_id, due_at, action, active_campaign(), _now()))
    conn.commit(); return cur.lastrowid


def close_follow_up(conn, follow_up_id):
    conn.execute("update follow_ups set status='done' where id=?", (follow_up_id,)); conn.commit()


def move_follow_up(conn, follow_up_id, due_at):
    conn.execute('update follow_ups set due_at=? where id=?', (due_at, follow_up_id)); conn.commit()


def due_follow_ups(conn, now_iso, campaign=None):
    q = "select * from follow_ups where status='open' and datetime(due_at)<=datetime(?)"
    args = [now_iso]
    if campaign:
        q += ' and campaign=?'; args.append(campaign)
    return conn.execute(q + ' order by datetime(due_at)', args).fetchall()


def record_reply(conn, person_id, channel, text):
    """A prospect answered: reply touch, person replied, open follow-ups closed. No automated message after this."""
    log_touch(conn, person_id, channel, 'reply', 'received', text)
    conn.execute("update people set status='replied', updated_at=? where id=?", (_now(), person_id))
    conn.execute("update follow_ups set status='closed' where person_id=? and status='open'", (person_id,))
    conn.commit()


PERSON_COLUMNS = {'role', 'linkedin_url', 'email', 'language', 'formality', 'priority', 'status', 'do_not_contact',
                  'variant', 'notes'}


def set_person(conn, person_id, **cols):
    bad = set(cols) - PERSON_COLUMNS
    if bad:
        raise ValueError(f'not a person column: {sorted(bad)}; use set-field for anything else')
    _set(conn, 'people', person_id, cols); conn.commit()


COMPANY_COLUMNS = {'qualified', 'disqualify_reason', 'notes'}


def set_company(conn, company_id, **cols):
    bad = set(cols) - COMPANY_COLUMNS
    if bad:
        raise ValueError(f'not a company column: {sorted(bad)}; use set-website or set-field')
    _set(conn, 'companies', company_id, cols); conn.commit()


def set_field(conn, entity, entity_id, key, value):
    conn.execute('insert into fields (entity, entity_id, key, value, updated_at) values (?,?,?,?,?) '
                 'on conflict(entity, entity_id, key) do update set value=excluded.value, updated_at=excluded.updated_at',
                 (entity, entity_id, key, value, _now()))
    conn.commit()


def get_fields(conn, entity, entity_id):
    return {r['key']: {'value': r['value'], 'updated_at': r['updated_at']} for r in
            conn.execute('select key, value, updated_at from fields where entity=? and entity_id=?', (entity, entity_id))}


def add_directive(conn, text, campaign=None, expires_at=None):
    cur = conn.execute('insert into directives (campaign, text, created_at, expires_at) values (?,?,?,?)',
                       (campaign, text, _now(), expires_at))
    conn.commit(); return cur.lastrowid


def active_directives(conn, campaign, now_iso=None):
    """Open directives for `campaign` or for all campaigns (campaign null) that have not expired."""
    now_iso = now_iso or _now()
    return [dict(r) for r in conn.execute(
        "select * from directives where status='active' and (campaign is null or campaign=?) "
        "and (expires_at is null or datetime(expires_at) > datetime(?)) order by id", (campaign, now_iso))]


def close_directive(conn, directive_id):
    conn.execute("update directives set status='done' where id=?", (directive_id,)); conn.commit()


def set_platform(conn, platform, status, note=''):
    conn.execute('insert into platform_state (platform, status, note, updated_at) values (?,?,?,?) '
                 'on conflict(platform) do update set status=excluded.status, note=excluded.note, updated_at=excluded.updated_at',
                 (platform, status, note, _now()))
    conn.commit()


def platform_ok(conn, platform):
    row = conn.execute('select status from platform_state where platform=?', (platform,)).fetchone()
    return row is None or row['status'] == 'ok'


def add_prospect(conn, *, name, role, company, website=None, linkedin_url=None, email=None, language=None, source=None):
    """Add one prospect with ITS OWN company, taken from the person's own card. The company is matched
    by real website if given, else by name (case-insensitive), else created with a placeholder website."""
    row = None
    if website:
        row = conn.execute('select id from companies where host=?', (host_of(website),)).fetchone()
    if not row:
        row = conn.execute('select id from companies where lower(name)=lower(?)', (company.strip(),)).fetchone()
    if row:
        cid = row['id']
        if website and conn.execute("select website like 'unknown-%' or website is null from companies where id=?",
                                    (cid,)).fetchone()[0]:
            cid = set_website(conn, cid, website)
    else:
        slug = re.sub(r'[^a-z0-9]+', '-', company.strip().lower()).strip('-')
        cid = upsert_company(conn, company.strip(), website or f'unknown-{slug}', source=source, qualified=1)
    fields = {k: v for k, v in dict(role=role, linkedin_url=linkedin_url, email=email, language=language,
                                    source=source).items() if v}
    if conn.execute('select qualified from companies where id=?', (cid,)).fetchone()[0] == 0:
        fields['do_not_contact'] = 1  # disqualified company: stored, never contacted
    return upsert_person(conn, name.strip(), cid, **fields)


def set_website(conn, company_id, website):
    """Replace a placeholder website with the real one. If another company already has that host,
    move this company's people there and drop the duplicate. Returns the id that is kept."""
    host = host_of(website)
    other = conn.execute('select id from companies where host=? and id!=?', (host, company_id)).fetchone()
    if other:
        conn.execute('update people set company_id=? where company_id=?', (other['id'], company_id))
        conn.execute("update fields set entity_id=? where entity='company' and entity_id=? and key not in "
                     "(select key from fields where entity='company' and entity_id=?)", (other['id'], company_id, other['id']))
        conn.execute("delete from fields where entity='company' and entity_id=?", (company_id,))
        conn.execute('delete from companies where id=?', (company_id,))
        conn.commit()
        return other['id']
    conn.execute('update companies set website=?, host=?, updated_at=? where id=?', (website, host, _now(), company_id))
    conn.commit()
    return company_id


def _hours(spec):
    """'23-06' -> {23, 0, ..., 5}: start hour inclusive, end hour exclusive, may wrap midnight."""
    a, b = (int(x) for x in spec.split('-'))
    return {h % 24 for h in range(a, b if b > a else b + 24)}


NIGHT_MIN_GAP = 19 * 60  # every 20 min at night; 19 allows for scheduler jitter


def tick_due(stamp=None, now=None, tz='UTC', night_hours='23-06'):
    """Night cadence: during `night_hours` (profile timezone) only every 20 minutes, by day every tick.
    Records the start time when the tick is due."""
    stamp = stamp or path('LAST_TICK')
    now = time.time() if now is None else now
    hour = datetime.fromtimestamp(now, ZoneInfo(tz)).hour
    try:
        last = float(open(stamp).read().strip() or 0)
    except (OSError, ValueError):
        last = 0
    if hour in _hours(night_hours) and now - last < NIGHT_MIN_GAP:
        return False
    with open(stamp, 'w') as f:
        f.write(str(now))
    return True


LOCK_STALE_SECONDS = 40 * 60  # ticks run up to ~30 min; a shorter window let two ticks overlap (2026-11-09)


def acquire_lock(lock=None, now=None):
    """One tick at a time. Returns False while another tick holds a fresh lock;
    a lock older than 40 minutes counts as left behind by a crashed tick and is taken over."""
    lock = lock or path('TICK.lock')
    now = time.time() if now is None else now
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            started = float(open(lock).read().strip() or 0)
        except (OSError, ValueError):
            started = 0
        if now - started < LOCK_STALE_SECONDS:
            return False
        os.remove(lock)
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    with os.fdopen(fd, 'w') as f:
        f.write(str(now))
    return True


def release_lock(lock=None):
    try:
        os.remove(lock or path('TICK.lock'))
    except FileNotFoundError:
        pass


def _counts(conn, campaign):
    where, args = ('where campaign=?', (campaign,)) if campaign else ('', ())
    return {
        'people': {r['status']: r['n'] for r in conn.execute(f'select status, count(*) n from people {where} group by 1', args)},
        'touches': {f"{r['channel']}:{r['kind']}:{r['status']}": r['n'] for r in
                    conn.execute(f'select channel, kind, status, count(*) n from touches {where} group by 1,2,3', args)},
    }


def status_report(conn, campaign=None):
    campaign = campaign or active_campaign()
    return {'campaign': campaign,
            'active': _counts(conn, campaign) if campaign else None,
            'all': _counts(conn, None),
            'platforms': {r['platform']: r['status'] for r in conn.execute('select * from platform_state')},
            'directives': active_directives(conn, campaign)}


def _company_id(conn, ref):
    """Company by id or by website/host."""
    if str(ref).isdigit():
        return int(ref)
    row = conn.execute('select id from companies where host=?', (host_of(ref),)).fetchone()
    if not row:
        raise SystemExit(f'no company with host {host_of(ref)}')
    return row['id']


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=None)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('init'); sub.add_parser('status')
    d = sub.add_parser('due'); d.add_argument('--now', default=_now()); d.add_argument('--all', action='store_true')
    pl = sub.add_parser('platform'); pl.add_argument('name'); pl.add_argument('state'); pl.add_argument('--note', default='')
    lk = sub.add_parser('lock'); lk.add_argument('action', choices=['acquire', 'release'])
    td = sub.add_parser('tick-due'); td.add_argument('--tz', default='UTC'); td.add_argument('--night', default='23-06')
    ws = sub.add_parser('set-website'); ws.add_argument('company_id', type=int); ws.add_argument('website')
    sf = sub.add_parser('set-field'); sf.add_argument('entity', choices=['company', 'person']); sf.add_argument('ref')
    sf.add_argument('key'); sf.add_argument('value')
    gf = sub.add_parser('get-fields'); gf.add_argument('entity', choices=['company', 'person']); gf.add_argument('ref')
    en = sub.add_parser('enroll'); en.add_argument('campaign'); en.add_argument('ids', nargs='*', type=int)
    en.add_argument('--from-campaign', help='enroll everyone from this campaign who accepted and was never messaged')
    dv = sub.add_parser('directive'); dsub = dv.add_subparsers(dest='action', required=True)
    da = dsub.add_parser('add'); da.add_argument('text'); da.add_argument('--campaign'); da.add_argument('--expires')
    dl = dsub.add_parser('list'); dl.add_argument('--campaign')
    dd = dsub.add_parser('done'); dd.add_argument('id', type=int)
    t = sub.add_parser('touch')
    for f in ('person_id', 'channel', 'kind', 'status'):
        t.add_argument(f)
    t.add_argument('--text'); t.add_argument('--variant')
    fu = sub.add_parser('follow-up'); fu.add_argument('person_id', type=int); fu.add_argument('due_at'); fu.add_argument('action')
    fd = sub.add_parser('follow-up-done'); fd.add_argument('id', type=int)
    fm = sub.add_parser('follow-up-move'); fm.add_argument('id', type=int); fm.add_argument('due_at')
    rp = sub.add_parser('reply'); rp.add_argument('person_id', type=int); rp.add_argument('channel'); rp.add_argument('text')
    sp = sub.add_parser('set-person'); sp.add_argument('person_id', type=int); sp.add_argument('pairs', nargs='+', help='column=value')
    sc = sub.add_parser('set-company'); sc.add_argument('ref'); sc.add_argument('pairs', nargs='+', help='column=value')
    qu = sub.add_parser('queue'); qu.add_argument('step', choices=['connect', 'message'])
    ap_ = sub.add_parser('add-prospect')
    for f in ('--name', '--role', '--company'):
        ap_.add_argument(f, required=True)
    for f in ('--website', '--linkedin', '--email', '--language', '--source'):
        ap_.add_argument(f)
    a = ap.parse_args(argv)
    if a.cmd == 'tick-due':
        ok = tick_due(tz=a.tz, night_hours=a.night)
        print('due' if ok else f'skip: night cadence (every 20 min, {a.night})'); return 0 if ok else 4
    if a.cmd == 'lock':
        if a.action == 'release':
            release_lock(); print('released'); return 0
        ok = acquire_lock(); print('acquired' if ok else 'busy: another tick is running'); return 0 if ok else 3
    conn = connect(a.db)
    if a.cmd == 'set-website':
        print(json.dumps({'company_id': set_website(conn, a.company_id, a.website)}))
    elif a.cmd == 'add-prospect':
        pid = add_prospect(conn, name=a.name, role=a.role, company=a.company, website=a.website,
                           linkedin_url=a.linkedin, email=a.email, language=a.language, source=a.source)
        row = conn.execute('select p.id, p.name, p.campaign, co.id cid, co.name company, co.website, p.do_not_contact '
                           'from people p join companies co on co.id=p.company_id where p.id=?', (pid,)).fetchone()
        print(json.dumps(dict(row)))
        if row['do_not_contact']:
            print('DO NOT CONTACT: company is disqualified'); return 5
    elif a.cmd == 'queue':
        print(json.dumps(queue(conn, a.step, active_campaign()), indent=2, ensure_ascii=False))
    elif a.cmd == 'touch':
        print(json.dumps({'touch_id': log_touch(conn, int(a.person_id), a.channel, a.kind, a.status, a.text, a.variant)}))
    elif a.cmd == 'follow-up':
        print(json.dumps({'follow_up_id': add_follow_up(conn, a.person_id, a.due_at, a.action)}))
    elif a.cmd == 'follow-up-done':
        close_follow_up(conn, a.id)
    elif a.cmd == 'follow-up-move':
        move_follow_up(conn, a.id, a.due_at)
    elif a.cmd == 'reply':
        record_reply(conn, a.person_id, a.channel, a.text)
    elif a.cmd == 'set-person':
        set_person(conn, a.person_id, **dict(p.split('=', 1) for p in a.pairs))
    elif a.cmd == 'set-company':
        set_company(conn, _company_id(conn, a.ref), **dict(p.split('=', 1) for p in a.pairs))
    elif a.cmd == 'set-field':
        eid = _company_id(conn, a.ref) if a.entity == 'company' else int(a.ref)
        set_field(conn, a.entity, eid, a.key, a.value)
    elif a.cmd == 'get-fields':
        eid = _company_id(conn, a.ref) if a.entity == 'company' else int(a.ref)
        print(json.dumps(get_fields(conn, a.entity, eid), indent=2))
    elif a.cmd == 'enroll':
        ids = a.ids + (accepted_unmessaged(conn, a.from_campaign) if a.from_campaign else [])
        print(json.dumps({'enrolled': enroll(conn, a.campaign, ids), 'campaign': a.campaign}))
    elif a.cmd == 'directive':
        if a.action == 'add':
            print(json.dumps({'id': add_directive(conn, a.text, a.campaign, a.expires)}))
        elif a.action == 'list':
            print(json.dumps(active_directives(conn, a.campaign or active_campaign()), indent=2))
        else:
            close_directive(conn, a.id)
    elif a.cmd == 'status': print(json.dumps(status_report(conn), indent=2))
    elif a.cmd == 'due':
        rows = [dict(r) for r in due_follow_ups(conn, a.now, None if a.all else active_campaign())]
        for r in rows:
            r['can_message'], r['reason'] = rules.can_message(conn, r['person_id'])
        print(json.dumps(rows, indent=2))
    elif a.cmd == 'platform': set_platform(conn, a.name, a.state, a.note)
    return 0


if __name__ == '__main__':
    sys.exit(main() or 0)
