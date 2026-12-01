"""Profile, campaign and template loading for the active campaign, and the `check` / `render` CLI the tick uses.
Files use a flat `key: value` frontmatter between --- lines; everything below it is prose for the agent."""
import argparse, glob, json, os, re, sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import ledger, rules

CORE_STEPS = ('guards', 'directives', 'inbox', 'connect', 'message', 'follow_up', 'journal')
SWITCHABLE = ('connect', 'message', 'follow_up')
CORE_CHANNELS = ('linkedin', 'email')
PROFILE_REQUIRED = ('sender_name', 'sender_first', 'timezone', 'daytime_hours', 'notification_email', 'voice_card')


class SetupError(Exception):
    """The tick must not send: the reason goes to the journal."""


def read_frontmatter(path):
    text = open(path, encoding='utf-8').read()
    m = re.match(r'---\n(.*?)\n---\n?(.*)', text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k, sep, v = line.partition(':')
        if sep and k.strip() and not line.startswith(' '):
            meta[k.strip()] = v.strip()
    return meta, m.group(2)


def _list(value):
    return [x.strip() for x in (value or '').split(',') if x.strip()]


def load_profile(home=None):
    p = os.path.join(home or ledger.home(), 'profile.md')
    if not os.path.exists(p):
        raise SetupError('setup needed: no profile.md')
    meta, _ = read_frontmatter(p)
    missing = [k for k in PROFILE_REQUIRED if not meta.get(k)]
    if missing:
        raise SetupError(f'setup needed: profile.md lacks {", ".join(missing)}')
    try:
        ZoneInfo(meta['timezone'])
    except Exception:
        raise SetupError(f'profile.md: unknown timezone {meta["timezone"]}')
    meta['brands'] = _list(meta.get('brands'))
    return meta


def load_templates(path):
    """`## name` sections with `key: value` lines (channel, variant, register, fallback, fallback_after, approved),
    a blank line, then the text. Prose before the first `##` and everything after `# Archive` is ignored."""
    text = open(path, encoding='utf-8').read()
    text = re.split(r'^# Archive\b.*$', text, maxsplit=1, flags=re.M)[0]
    templates = []
    for block in re.split(r'^## ', text, flags=re.M)[1:]:
        head, _, rest = block.partition('\n')
        meta_part, _, body = rest.strip('\n').partition('\n\n')
        meta = {}
        for line in meta_part.splitlines():
            k, sep, v = line.partition(':')
            if not sep or not re.fullmatch(r'[a-z_]+', k.strip()):
                raise SetupError(f'{path}: template {head.strip()} needs key: value lines, a blank line, then the text')
            meta[k.strip()] = v.strip()
        body = re.split(r'^# ', body, flags=re.M)[0].strip()
        if not body or 'channel' not in meta:
            raise SetupError(f'{path}: template {head.strip()} needs a channel line and a text')
        templates.append({'name': head.strip(), 'text': body, **meta,
                          'variant': meta.get('variant') or None, 'register': meta.get('register') or None})
    names = {t['name'] for t in templates}
    for t in templates:
        if t.get('fallback') and t['fallback'] not in names:
            raise SetupError(f'{path}: template {t["name"]} falls back to unknown template {t["fallback"]}')
    return templates


def load_campaign(name, home=None):
    home = home or ledger.home()
    folder = os.path.join(home, 'campaigns', name)
    if not os.path.isfile(os.path.join(folder, 'campaign.md')):
        raise SetupError(f'active campaign {name} has no campaigns/{name}/campaign.md')
    meta, prose = read_frontmatter(os.path.join(folder, 'campaign.md'))
    if meta.get('name') != name:
        raise SetupError(f'campaign.md name {meta.get("name")!r} does not match folder {name}')
    steps = {s: meta.get(s, 'on') for s in SWITCHABLE}
    bad = [f'{s}: {v}' for s, v in steps.items() if v not in ('on', 'off')]
    if bad:
        raise SetupError(f'campaign {name}: switches must be on or off ({"; ".join(bad)})')
    user_steps = _list(meta.get('user_steps'))
    clash = [s for s in user_steps if s.replace('-', '_') in CORE_STEPS]
    if clash:
        raise SetupError(f'campaign {name}: user step {", ".join(clash)} is named like a core step; core steps cannot be replaced')
    for s in user_steps:
        if not os.path.isfile(os.path.join(home, 'steps', s, 'step.md')):
            raise SetupError(f'campaign {name}: user step {s} has no steps/{s}/step.md')
    limits = dict(rules.CHAR_LIMITS)
    recipes = {}
    for r in sorted(glob.glob(os.path.join(folder, 'channels', '*.md'))):
        rmeta, _ = read_frontmatter(r)
        recipes[os.path.basename(r)[:-3]] = r
        for pair in _list(rmeta.get('char_limits')):
            k, _, v = pair.partition('=')
            limits[k.strip()] = int(v)
    channels = _list(meta.get('channels'))
    unknown = [c for c in channels if c not in CORE_CHANNELS and c not in recipes]
    if not channels or unknown:
        raise SetupError(f'campaign {name}: channels must list {", ".join(CORE_CHANNELS)} or a recipe in channels/ '
                         f'(unknown: {", ".join(unknown) or "none listed"})')
    caps = dict(rules.LINKEDIN_CAPS)
    for k, default in rules.LINKEDIN_CAPS.items():
        if meta.get(f'linkedin_{k}'):
            v = int(meta[f'linkedin_{k}'])
            if v > default:
                raise SetupError(f'campaign {name}: linkedin_{k} {v} is above the core limit {default}; campaigns may only lower it')
            caps[k] = v
    if not os.path.isfile(os.path.join(folder, 'messages.md')):
        raise SetupError(f'campaign {name} has no messages.md')
    templates = load_templates(os.path.join(folder, 'messages.md'))
    roles = meta.get('roles') or 'any'
    if roles not in ('any', 'decision_maker'):
        try:
            re.compile(roles)
        except re.error as e:
            raise SetupError(f'campaign {name}: roles is not a valid pattern ({e})')
    return {'name': name, 'folder': folder, 'meta': meta, 'prose': prose, 'steps': steps, 'user_steps': user_steps, 'roles': roles,
            'channels': channels, 'recipes': recipes, 'char_limits': limits, 'linkedin_caps': caps,
            'min_interactions': int(meta.get('min_interactions') or 0), 'templates': templates}


def check(now=None, home=None):
    """Everything the tick needs before step 1, or SetupError with the journal reason."""
    profile = load_profile(home)
    name = ledger.active_campaign()
    if not name:
        raise SetupError('no active campaign')
    try:
        camp = load_campaign(name, home)
    except ValueError as e:  # a number setting that is not a number
        raise SetupError(f'campaign {name}: {e}')
    return profile, camp


def role_matches(roles, role):
    """Campaign `roles`: `any`, `decision_maker` (core check) or a case-insensitive regex on the person's role."""
    if roles == 'any':
        return True
    if roles == 'decision_maker':
        return rules.is_decision_maker(role)
    return bool(role and re.search(roles, role, re.I))


def queue_for(conn, step, camp, now_iso=None):
    """The ledger queue for the active campaign, narrowed to the campaign's target roles."""
    return [p for p in ledger.queue(conn, step, camp['name'], now_iso) if role_matches(camp['roles'], p['role'])]


def pick_template(templates, name, register, variant):
    cands = [t for t in templates if t['name'] == name]
    if not cands:
        return None
    regs = [t for t in cands if t['register'] == register] or [t for t in cands if t['register'] is None]
    if not regs:
        return None
    variants = sorted({t['variant'] for t in regs if t['variant']})
    if variants:
        regs = [t for t in regs if t['variant'] == variant] or regs
    return regs[0]


def render_for(conn, person_id, template_name, profile, camp, now=None):
    p = conn.execute('select * from people where id=?', (person_id,)).fetchone()
    if p is None:
        return {'ok': False, 'reason': f'no person {person_id}'}
    c = conn.execute('select * from companies where id=?', (p['company_id'],)).fetchone()
    register = p['formality'] or rules.formality_for(p['language'], None)
    variant = p['variant']
    names = {t['variant'] for t in camp['templates'] if t['name'] == template_name and t['variant']}
    if names and variant not in names:
        variant = rules.assign_variant(person_id, sorted(names))
        conn.execute('update people set variant=? where id=?', (variant, person_id)); conn.commit()
    primary = pick_template(camp['templates'], template_name, register, variant)
    if primary is None:
        return {'ok': False, 'reason': f'no template {template_name} for register {register}'}
    fields = {'company': {k: v['value'] for k, v in ledger.get_fields(conn, 'company', c['id']).items()} if c else {},
              'person': {k: v['value'] for k, v in ledger.get_fields(conn, 'person', person_id).items()}}
    values = rules.template_values(dict(p), dict(c) if c else {}, fields, profile, register)
    reachable = conn.execute("select min(created_at) from touches where person_id=? and kind='connect' and status='accepted'",
                             (person_id,)).fetchone()[0] or p['created_at']  # no accept (cold email): since added
    t, text = rules.choose_template(primary, camp['templates'], values, reachable, now)
    if t is None:
        missing = [k for k in rules.placeholders(primary['text']) if not values.get(k)]
        return {'ok': False, 'reason': f'unfilled placeholder: {", ".join(missing)}', 'template': primary['name']}
    errors = rules.validate_message(text, channel=t['channel'], person_name=p['name'], company_name=c['name'] if c else None,
                                    brands=profile['brands'], char_limits=camp['char_limits'])
    if not t.get('approved'):  # only templates the user approved go out on their own
        errors.append(f'template {t["name"]} not approved')
    out = {'ok': not errors, 'template': t['name'], 'variant': t['variant'] or variant, 'register': t['register'],
           'channel': t['channel'], 'text': text, 'errors': errors}
    if t.get('subject'):
        out['subject'] = rules.render(t['subject'], values)
        if out['subject'] is None:
            out.update(ok=False, errors=errors + ['unfilled placeholder in subject'])
    return out


def validate_for(conn, person_id, channel, text, profile, camp, referral_recorded=False):
    """Validation for freely written text (follow-ups, warm replies), same checks as rendered templates."""
    p = conn.execute('select p.name, c.name company from people p left join companies c on c.id=p.company_id where p.id=?',
                     (person_id,)).fetchone()
    errors = rules.validate_message(text, channel=channel, person_name=p['name'], company_name=p['company'],
                                    brands=profile['brands'], char_limits=camp['char_limits'], referral_recorded=referral_recorded)
    return {'ok': not errors, 'errors': errors}


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('check')
    r = sub.add_parser('render'); r.add_argument('--person', type=int, required=True); r.add_argument('--template', required=True)
    r.add_argument('--now')
    qu = sub.add_parser('queue'); qu.add_argument('step', choices=['connect', 'message'])
    v = sub.add_parser('validate'); v.add_argument('--person', type=int, required=True); v.add_argument('--channel', required=True)
    v.add_argument('--text', required=True); v.add_argument('--referral-recorded', action='store_true')
    a = ap.parse_args(argv)
    now = datetime.fromisoformat(a.now) if getattr(a, 'now', None) else datetime.now(timezone.utc)
    try:
        profile, camp = check()
    except SetupError as e:
        print(json.dumps({'ok': False, 'reason': str(e)})); return 2
    conn = ledger.connect()
    if a.cmd == 'check':
        print(json.dumps({
            'ok': True, 'campaign': camp['name'], 'steps': camp['steps'], 'user_steps': camp['user_steps'],
            'channels': camp['channels'], 'recipes': camp['recipes'], 'char_limits': camp['char_limits'],
            'min_interactions': camp['min_interactions'], 'daytime': rules.in_daytime(profile, now),
            'night_hours': profile.get('night_hours', '23-06'), 'timezone': profile['timezone'],
            'linkedin': rules.linkedin_budget(conn, camp['linkedin_caps'], profile, now),
            'platforms': {r['platform']: r['status'] for r in conn.execute('select * from platform_state')},
            'directives': ledger.active_directives(conn, camp['name']),
            'templates': sorted({t['name'] for t in camp['templates']})}, indent=2))
        return 0
    if a.cmd == 'queue':
        print(json.dumps(queue_for(conn, a.step, camp), indent=2, ensure_ascii=False)); return 0
    if a.cmd == 'validate':
        out = validate_for(conn, a.person, a.channel, a.text, profile, camp, a.referral_recorded)
    else:
        out = render_for(conn, a.person, a.template, profile, camp, now)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main() or 0)
