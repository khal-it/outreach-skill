import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(__file__))
import ledger


class HomeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'OUTREACH_HOME': self.dir.name})
        self.env.start()

    def tearDown(self):
        self.env.stop(); self.dir.cleanup()

    def activate(self, name):
        with open(os.path.join(self.dir.name, 'ACTIVE'), 'w') as f:
            f.write(name + '\n')


class SavedHomeTest(unittest.TestCase):
    def test_env_then_saved_file_then_default(self):
        with tempfile.TemporaryDirectory() as d:
            saved = os.path.join(d, 'home')
            with mock.patch.object(ledger, 'SAVED_HOME', saved), mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(ledger.home(), os.path.expanduser('~/norlin-outreach'))
                with open(saved, 'w') as f:
                    f.write('/tmp/other-home\n')
                self.assertEqual(ledger.home(), '/tmp/other-home')
                os.environ['OUTREACH_HOME'] = '/tmp/env-home'
                self.assertEqual(ledger.home(), '/tmp/env-home')


class OutreachHomeTest(HomeTest):
    def test_env_var_moves_every_runtime_path(self):
        self.activate('cold-q1')
        self.assertEqual(ledger.active_campaign(), 'cold-q1')
        conn = ledger.connect(); conn.close()
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, 'ledger.db')))
        self.assertTrue(ledger.acquire_lock(now=1000))
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, 'TICK.lock')))
        ledger.release_lock()
        self.assertTrue(ledger.tick_due(now=12 * 3600))  # 12:00 UTC, daytime
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, 'LAST_TICK')))
        self.assertEqual(ledger.path('profile.md'), os.path.join(self.dir.name, 'profile.md'))

    def test_no_active_campaign(self):
        self.assertIsNone(ledger.active_campaign())


class LedgerTest(HomeTest):
    def setUp(self):
        super().setUp()
        self.conn = ledger.connect()

    def tearDown(self):
        self.conn.close(); super().tearDown()

    def test_upsert_company_is_idempotent_by_host(self):
        a = ledger.upsert_company(self.conn, 'Softr', 'https://www.softr.io/')
        b = ledger.upsert_company(self.conn, 'Softr GmbH', 'softr.io', qualified=1)
        self.assertEqual(a, b)
        row = self.conn.execute('select host, qualified from companies where id=?', (a,)).fetchone()
        self.assertEqual((row['host'], row['qualified']), ('softr.io', 1))

    def test_upsert_person_by_name_and_company(self):
        c = ledger.upsert_company(self.conn, 'Softr', 'softr.io')
        p1 = ledger.upsert_person(self.conn, 'Katerina Simonova', c)
        p2 = ledger.upsert_person(self.conn, 'Katerina Simonova', c, role='Growth manager')
        self.assertEqual(p1, p2)

    def test_touch_and_follow_up_take_active_campaign(self):
        self.activate('cold-q1')
        c = ledger.upsert_company(self.conn, 'X', 'x.com')
        p = ledger.upsert_person(self.conn, 'A', c)
        ledger.log_touch(self.conn, p, 'linkedin', 'message', 'sent')
        ledger.add_follow_up(self.conn, p, '2026-12-03T10:00:00+00:00', 'linkedin_follow_up')
        self.assertEqual(self.conn.execute('select campaign from people where id=?', (p,)).fetchone()[0], 'cold-q1')
        self.assertEqual(self.conn.execute('select campaign from touches').fetchone()[0], 'cold-q1')
        self.assertEqual(self.conn.execute('select campaign from follow_ups').fetchone()[0], 'cold-q1')

    def test_enroll_keeps_earlier_touches(self):
        self.activate('event-2026')
        c = ledger.upsert_company(self.conn, 'X', 'x.com')
        a = ledger.upsert_person(self.conn, 'A', c)  # accepted, never messaged
        b = ledger.upsert_person(self.conn, 'B', c)  # accepted and messaged
        n = ledger.upsert_person(self.conn, 'N', c)  # never accepted
        for p in (a, b):
            ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'accepted')
        ledger.log_touch(self.conn, b, 'linkedin', 'message', 'sent')
        ids = ledger.accepted_unmessaged(self.conn, 'event-2026')
        self.assertEqual(ids, [a])
        ledger.enroll(self.conn, 'event-2026-after', ids)
        camp = {r['id']: r['campaign'] for r in self.conn.execute('select id, campaign from people')}
        self.assertEqual(camp, {a: 'event-2026-after', b: 'event-2026', n: 'event-2026'})
        self.assertEqual(self.conn.execute('select campaign from touches where person_id=?', (a,)).fetchone()[0], 'event-2026')

    def test_queues_apply_contact_rules(self):
        self.activate('c')
        x = ledger.upsert_company(self.conn, 'X', 'x.com')
        bad = ledger.upsert_company(self.conn, 'Rival', 'rival.com', qualified=0)
        a = ledger.upsert_person(self.conn, 'A', x, priority=2)
        b = ledger.upsert_person(self.conn, 'B', x, priority=1)
        ledger.upsert_person(self.conn, 'R', bad)
        ledger.upsert_person(self.conn, 'D', x, do_not_contact=1)
        self.assertEqual([p['id'] for p in ledger.queue(self.conn, 'connect', 'c')], [b, a])
        ledger.log_touch(self.conn, a, 'linkedin', 'connect', 'accepted')
        ledger.log_touch(self.conn, b, 'linkedin', 'connect', 'accepted')
        self.assertEqual([p['id'] for p in ledger.queue(self.conn, 'message', 'c')], [b])  # one per company
        ledger.upsert_company(self.conn, 'X', 'x.com', qualified=0)
        self.assertEqual(ledger.queue(self.conn, 'message', 'c'), [])  # disqualified after the accept
        ledger.upsert_company(self.conn, 'X', 'x.com', qualified=1)
        ledger.log_touch(self.conn, b, 'linkedin', 'message', 'sent')
        self.assertEqual(ledger.queue(self.conn, 'message', 'c'), [])  # one open cold contact per company
        ledger.record_reply(self.conn, b, 'linkedin', 'yes')
        self.assertEqual(self.conn.execute('select status from people where id=?', (b,)).fetchone()[0], 'replied')
        self.assertEqual(ledger.queue(self.conn, 'message', 'c'), [])  # colleague replied

    def test_queue_keeps_company_rules_within_one_tick(self):
        self.activate('c')
        x = ledger.upsert_company(self.conn, 'X', 'x.com')
        a, b = (ledger.upsert_person(self.conn, n, x) for n in ('A', 'B'))
        for p in (a, b):
            ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'accepted')
        self.assertEqual([p['id'] for p in ledger.queue(self.conn, 'message', 'c')], [a])  # one cold contact per company
        y = ledger.upsert_company(self.conn, 'Y', 'y.com')
        ys = [ledger.upsert_person(self.conn, f'Y{i}', y) for i in range(8)]
        for p in ys[:4]:
            ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'sent')
        self.assertEqual([p['id'] for p in ledger.queue(self.conn, 'connect', 'c') if p['company_id'] == y], [ys[4]])

    def test_drafted_and_dry_run_touches_in_queues(self):
        self.activate('c')
        x = ledger.upsert_company(self.conn, 'X', 'x.com')
        a = ledger.upsert_person(self.conn, 'A', x)
        ledger.log_touch(self.conn, a, 'linkedin', 'connect', 'dry_run')
        self.assertEqual([p['id'] for p in ledger.queue(self.conn, 'connect', 'c')], [a])  # dry run sent nothing
        ledger.log_touch(self.conn, a, 'linkedin', 'connect', 'drafted')
        self.assertEqual(ledger.queue(self.conn, 'connect', 'c'), [])
        ledger.log_touch(self.conn, a, 'linkedin', 'connect', 'accepted')
        ledger.log_touch(self.conn, a, 'linkedin', 'message', 'dry_run')
        self.assertEqual([p['id'] for p in ledger.queue(self.conn, 'message', 'c')], [a])
        ledger.log_touch(self.conn, a, 'linkedin', 'message', 'drafted')
        self.assertEqual(ledger.queue(self.conn, 'message', 'c'), [])  # waits for the user's approval

    def test_set_company_disqualifies(self):
        self.activate('c')
        x = ledger.upsert_company(self.conn, 'Rival', 'rival.com')
        old = ledger.upsert_person(self.conn, 'A', x)
        self.assertEqual(ledger.main(['set-company', 'rival.com', 'qualified=0', 'disqualify_reason=competitor']), 0)
        self.assertNotIn(old, [p['id'] for p in ledger.queue(ledger.connect(), 'connect', 'c')])
        new = ledger.add_prospect(ledger.connect(), name='B', role='CMO', company='Rival')
        self.assertEqual(self.conn.execute('select do_not_contact from people where id=?', (new,)).fetchone()[0], 1)
        with self.assertRaises(ValueError):
            ledger.set_company(self.conn, x, host='y.com')

    def test_follow_up_done_and_move(self):
        x = ledger.upsert_company(self.conn, 'X', 'x.com')
        p = ledger.upsert_person(self.conn, 'A', x)
        f = ledger.add_follow_up(self.conn, p, '2026-12-03T10:00:00+00:00', 'linkedin_follow_up')
        g = ledger.add_follow_up(self.conn, p, '2026-12-03T11:00:00+00:00', 'linkedin_follow_up')
        self.assertEqual(ledger.main(['follow-up-done', str(f)]), 0)
        self.assertEqual(ledger.main(['follow-up-move', str(g), '2026-12-10T09:00:00+00:00']), 0)
        conn = ledger.connect()
        self.assertEqual(ledger.due_follow_ups(conn, '2026-12-04T00:00:00+00:00'), [])  # sent one gone, other moved
        self.assertEqual([r['id'] for r in ledger.due_follow_ups(conn, '2026-12-10T09:00:00+00:00')], [g])

    def test_reply_closes_follow_ups(self):
        x = ledger.upsert_company(self.conn, 'X', 'x.com')
        p = ledger.upsert_person(self.conn, 'A', x)
        ledger.add_follow_up(self.conn, p, '2026-12-03T10:00:00+00:00', 'linkedin_follow_up')
        ledger.record_reply(self.conn, p, 'linkedin', 'stop')
        self.assertEqual(ledger.due_follow_ups(self.conn, '2026-12-04T00:00:00+00:00'), [])
        with self.assertRaises(ValueError):
            ledger.set_person(self.conn, p, company_id=3)
        ledger.set_person(self.conn, p, do_not_contact=1)
        self.assertEqual(self.conn.execute('select do_not_contact from people where id=?', (p,)).fetchone()[0], 1)

    def test_old_ledger_gets_campaign_columns(self):
        db = os.path.join(self.dir.name, 'old.db')
        import sqlite3
        old = sqlite3.connect(db)
        old.executescript('create table people (id integer primary key, name text not null, company_id integer, status text);'
                          'create table touches (id integer primary key, person_id integer, kind text);'
                          'create table follow_ups (id integer primary key, person_id integer);')
        old.close()
        conn = ledger.connect(db)
        for t in ('people', 'touches', 'follow_ups'):
            self.assertIn('campaign', {r['name'] for r in conn.execute(f'pragma table_info({t})')})
        conn.close()

    def test_touch_kinds_validated(self):
        c = ledger.upsert_company(self.conn, 'X', 'x.com')
        p = ledger.upsert_person(self.conn, 'A', c)
        ledger.log_touch(self.conn, p, 'linkedin', 'reply/received', 'x')
        ledger.log_touch(self.conn, p, 'linkedin', 'accepted', 'done')
        rows = [tuple(r) for r in self.conn.execute('select kind, status from touches order by id')]
        self.assertEqual(rows, [('reply', 'received'), ('connect', 'accepted')])
        with self.assertRaisesRegex(ValueError, 'linkedin_message'):
            ledger.log_touch(self.conn, p, 'linkedin', 'linkedin_message', 'sent')
        self.assertEqual(self.conn.execute('select count(*) from touches').fetchone()[0], 2)

    def test_fields_set_overwrite_read(self):
        c = ledger.upsert_company(self.conn, 'Acme', 'acme.com')
        ledger.set_field(self.conn, 'company', c, 'demo_link', 'https://a/1')
        f = ledger.get_fields(self.conn, 'company', c)
        self.assertEqual(f['demo_link']['value'], 'https://a/1')
        self.assertTrue(f['demo_link']['updated_at'])
        ledger.set_field(self.conn, 'company', c, 'demo_link', 'https://a/2')
        self.assertEqual({k: v['value'] for k, v in ledger.get_fields(self.conn, 'company', c).items()},
                         {'demo_link': 'https://a/2'})
        self.assertEqual(ledger.get_fields(self.conn, 'person', c), {})

    def test_fields_cli_by_host(self):
        ledger.upsert_company(self.conn, 'Acme', 'acme.com')
        ledger.main(['set-field', 'company', 'https://www.acme.com/', 'hook', 'saw your talk'])
        c = self.conn.execute("select id from companies where host='acme.com'").fetchone()[0]
        self.assertEqual(ledger.get_fields(self.conn, 'company', c)['hook']['value'], 'saw your talk')

    def test_active_directives(self):
        mine = ledger.add_directive(self.conn, 'no connects today', 'cold-q1')
        everyone = ledger.add_directive(self.conn, 'no Friday slots')
        ledger.add_directive(self.conn, 'other', 'other-campaign')
        ledger.add_directive(self.conn, 'old', 'cold-q1', expires_at='2026-11-30T00:00:00+00:00')
        closed = ledger.add_directive(self.conn, 'closed', 'cold-q1')
        ledger.close_directive(self.conn, closed)
        got = [d['id'] for d in ledger.active_directives(self.conn, 'cold-q1', '2026-12-01T10:00:00+00:00')]
        self.assertEqual(got, [mine, everyone])

    def test_directive_expires_without_closing(self):
        d = ledger.add_directive(self.conn, 'pause email', expires_at='2026-12-01T12:00:00+00:00')
        self.assertEqual([x['id'] for x in ledger.active_directives(self.conn, 'c', '2026-12-01T11:59:00+00:00')], [d])
        self.assertEqual(ledger.active_directives(self.conn, 'c', '2026-12-01T12:00:01+00:00'), [])

    def test_status_report_shape(self):
        self.activate('a')
        c = ledger.upsert_company(self.conn, 'X', 'x.com')
        p = ledger.upsert_person(self.conn, 'A', c)
        ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'sent')
        self.activate('b')
        q = ledger.upsert_person(self.conn, 'B', c)
        ledger.log_touch(self.conn, q, 'linkedin', 'connect', 'sent')
        ledger.add_directive(self.conn, 'only b', 'b')
        ledger.set_platform(self.conn, 'linkedin', 'ok')
        r = ledger.status_report(self.conn)
        self.assertEqual(r['campaign'], 'b')
        self.assertEqual(r['active']['touches'], {'linkedin:connect:sent': 1})
        self.assertEqual(r['active']['people'], {'new': 1})
        self.assertEqual(r['all']['touches'], {'linkedin:connect:sent': 2})
        self.assertEqual(r['platforms'], {'linkedin': 'ok'})
        self.assertEqual([d['text'] for d in r['directives']], ['only b'])

    def test_due_follow_ups(self):
        c = ledger.upsert_company(self.conn, 'X', 'x.com')
        p = ledger.upsert_person(self.conn, 'A', c)
        ledger.add_follow_up(self.conn, p, '2026-11-09T10:00:00', 'linkedin_follow_up')
        ledger.add_follow_up(self.conn, p, '2026-11-12T10:00:00', 'email_follow_up')
        due = ledger.due_follow_ups(self.conn, '2026-11-10T00:00:00')
        self.assertEqual([d['action'] for d in due], ['linkedin_follow_up'])
        # space-separated due dates must not fire early against ISO 'now' (' ' sorts before 'T')
        ledger.add_follow_up(self.conn, p, '2026-11-10 18:00:00', 'late_same_day')
        due = ledger.due_follow_ups(self.conn, '2026-11-10T08:00:00.000000+00:00')
        self.assertNotIn('late_same_day', [d['action'] for d in due])

    def test_tick_lock(self):
        self.assertTrue(ledger.acquire_lock(now=1000))
        self.assertFalse(ledger.acquire_lock(now=1000 + 60))          # another tick is running
        self.assertFalse(ledger.acquire_lock(now=1000 + 25 * 60))     # still held at 25 min
        self.assertTrue(ledger.acquire_lock(now=1000 + 45 * 60))      # stale after 40 min
        ledger.release_lock()
        self.assertTrue(ledger.acquire_lock(now=2000))

    def test_set_website_replaces_placeholder(self):
        c = ledger.upsert_company(self.conn, 'Flowlakes', 'unknown-flowlakes')
        ledger.set_website(self.conn, c, 'https://www.flowlakes.com/')
        row = self.conn.execute('select website, host from companies where id=?', (c,)).fetchone()
        self.assertEqual((row['website'], row['host']), ('https://www.flowlakes.com/', 'flowlakes.com'))

    def test_set_website_merges_into_existing_company(self):
        real = ledger.upsert_company(self.conn, 'Enfuce', 'https://enfuce.com')
        ledger.set_field(self.conn, 'company', real, 'demo_link', 'L')
        dup = ledger.upsert_company(self.conn, 'Enfuce', 'unknown-enfuce')
        ledger.set_field(self.conn, 'company', dup, 'demo_link', 'stale')
        ledger.set_field(self.conn, 'company', dup, 'hook', 'H')
        p = ledger.upsert_person(self.conn, 'Vanessa Schotes', dup)
        kept = ledger.set_website(self.conn, dup, 'enfuce.com')
        self.assertEqual(kept, real)
        self.assertEqual(self.conn.execute('select company_id from people where id=?', (p,)).fetchone()[0], real)
        self.assertIsNone(self.conn.execute('select 1 from companies where id=?', (dup,)).fetchone())
        self.assertEqual({k: v['value'] for k, v in ledger.get_fields(self.conn, 'company', real).items()},
                         {'demo_link': 'L', 'hook': 'H'})
        self.assertEqual(ledger.get_fields(self.conn, 'company', dup), {})

    def test_add_prospect_keeps_companies_apart(self):
        a = ledger.add_prospect(self.conn, name='Anna Maznova', role='Head of Growth', company='Zeely')
        b = ledger.add_prospect(self.conn, name='Ali Enes Bozuyuk', role='Head of Growth', company='Feedance')
        ca = self.conn.execute('select co.name from people p join companies co on co.id=p.company_id where p.id=?', (a,)).fetchone()[0]
        cb = self.conn.execute('select co.name from people p join companies co on co.id=p.company_id where p.id=?', (b,)).fetchone()[0]
        self.assertEqual((ca, cb), ('Zeely', 'Feedance'))

    def test_add_prospect_reuses_company_and_real_website(self):
        real = ledger.upsert_company(self.conn, 'Enfuce', 'https://enfuce.com')
        p = ledger.add_prospect(self.conn, name='Vanessa Schotes', role='CMO', company='Enfuce', website='enfuce.com')
        q = ledger.add_prospect(self.conn, name='Nicole Heringer', role='VP', company='enfuce')
        ids = {self.conn.execute('select company_id from people where id=?', (x,)).fetchone()[0] for x in (p, q)}
        self.assertEqual(ids, {real})

    def test_add_prospect_at_disqualified_company_is_blocked(self):
        ledger.upsert_company(self.conn, 'ChatPlace', 'chatplace.io', qualified=0)
        p = ledger.add_prospect(self.conn, name='Aleksandra K', role='CMO', company='ChatPlace')
        self.assertEqual(self.conn.execute('select do_not_contact from people where id=?', (p,)).fetchone()[0], 1)

    def test_night_cadence_in_profile_timezone(self):
        from datetime import datetime, timezone
        t = lambda h, m: datetime(2026, 11, 9, h, m, tzinfo=timezone.utc).timestamp()
        tick = lambda h, m: ledger.tick_due(now=t(h, m), tz='Europe/Berlin', night_hours='23-06')  # UTC+1 in November
        self.assertTrue(tick(22, 0))          # 23:00 Berlin, first tick of the night
        self.assertFalse(tick(22, 10))        # only 10 min later at night
        self.assertTrue(tick(22, 20))         # 20 min later
        self.assertTrue(tick(5, 0))           # 06:00 Berlin: day again, every tick runs
        self.assertTrue(tick(5, 10))

    def test_platform_state(self):
        self.assertTrue(ledger.platform_ok(self.conn, 'linkedin'))
        ledger.set_platform(self.conn, 'linkedin', 'blocked', 'captcha')
        self.assertFalse(ledger.platform_ok(self.conn, 'linkedin'))


if __name__ == '__main__':
    unittest.main()
