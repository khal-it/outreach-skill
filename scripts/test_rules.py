import os, sys, tempfile, unittest
from datetime import datetime, timezone
from unittest import mock
sys.path.insert(0, os.path.dirname(__file__))
import ledger, rules

PROFILE = {'sender_name': 'Max Muster', 'sender_first': 'Max', 'timezone': 'Europe/Berlin', 'daytime_hours': '08-22',
           'sign_off_en': 'Cheers, Max', 'sign_off_du': 'LG Max', 'brands': ['acmebot']}


class DbTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'OUTREACH_HOME': self.dir.name}); self.env.start()
        self.conn = ledger.connect()
        self.c = ledger.upsert_company(self.conn, 'X', 'x.com')

    def tearDown(self):
        self.conn.close(); self.env.stop(); self.dir.cleanup()


class RulesTest(DbTest):
    def test_message_cap_and_reply_stop(self):
        p = ledger.upsert_person(self.conn, 'A', self.c)
        for _ in range(3):
            ledger.log_touch(self.conn, p, 'eventapp', 'meet', 'sent')
        self.assertEqual(rules.can_message(self.conn, p), (False, 'message cap reached'))
        q = ledger.upsert_person(self.conn, 'B', self.c)
        ledger.log_touch(self.conn, q, 'linkedin', 'reply', 'received')
        self.assertEqual(rules.can_message(self.conn, q), (False, 'replied'))

    def test_cap_counts_every_channel_and_campaign(self):
        p = ledger.upsert_person(self.conn, 'A', self.c)
        with open(os.path.join(self.dir.name, 'ACTIVE'), 'w') as f: f.write('one')
        ledger.log_touch(self.conn, p, 'eventapp', 'meet', 'sent')
        with open(os.path.join(self.dir.name, 'ACTIVE'), 'w') as f: f.write('two')
        for _ in range(2):
            ledger.log_touch(self.conn, p, 'linkedin', 'message', 'sent')
        self.assertEqual(rules.can_message(self.conn, p), (False, 'message cap reached'))

    def test_connect_notes_do_not_count(self):
        p = ledger.upsert_person(self.conn, 'A', self.c)
        for _ in range(3):
            ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'sent')
        self.assertEqual(rules.can_message(self.conn, p), (True, ''))

    def test_do_not_contact(self):
        p = ledger.upsert_person(self.conn, 'A', self.c, do_not_contact=1)
        self.assertEqual(rules.can_message(self.conn, p), (False, 'do not contact'))

    def test_one_open_cold_contact_per_company(self):
        a = ledger.upsert_person(self.conn, 'A', self.c)
        ledger.upsert_person(self.conn, 'B', self.c)
        self.assertTrue(rules.company_free_for_cold(self.conn, self.c, '2026-11-10T10:00:00+00:00'))
        self.conn.execute("insert into touches (person_id, channel, kind, status, created_at) values (?, 'linkedin', 'message', 'sent', '2026-11-10T09:00:00+00:00')", (a,))
        self.assertFalse(rules.company_free_for_cold(self.conn, self.c, '2026-11-10T10:00:00+00:00'))
        self.assertTrue(rules.company_free_for_cold(self.conn, self.c, '2026-11-12T09:30:00+00:00'))  # 48h passed
        ledger.log_touch(self.conn, a, 'linkedin', 'reply', 'received')
        self.assertFalse(rules.company_free_for_cold(self.conn, self.c, '2026-11-12T09:30:00+00:00'))  # colleague replied

    def test_company_slots(self):
        for i in range(4):
            p = ledger.upsert_person(self.conn, f'P{i}', self.c)
            ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'sent')
        self.assertEqual(rules.company_slots_left(self.conn, self.c), 1)

    def test_decision_maker(self):
        for role in ('CEO', 'Co-founder & CTO', 'Founder & CEO', 'CMO / CCO', 'Head of Growth', 'VP',
                     'Geschäftsführer', 'Managing Director', 'Head of Business Development & Sales',
                     'Chief Growth Officer', 'Director of Marketing', 'COO', 'Partner'):
            self.assertTrue(rules.is_decision_maker(role), role)
        for role in ('BDR', 'Product Owner', 'Tech Strategic Partner', 'Real Estate Advisor', 'Global Payroll Consultant', 'AI Engineer',
                     'Account Executive', 'Marketing specialist', 'Customer service Manager', 'Deployment Engineer', None, ''):
            self.assertFalse(rules.is_decision_maker(role), role)

    def test_formality(self):
        self.assertEqual(rules.formality_for('de', 2012), 'du')
        self.assertEqual(rules.formality_for('de', 1994), 'sie')
        self.assertEqual(rules.formality_for('en', 1990), 'en')

    def test_variant_assignment_is_stable(self):
        v = ['A', 'B']
        self.assertEqual(rules.assign_variant(7, v), rules.assign_variant(7, v))
        self.assertEqual({rules.assign_variant(i, v) for i in range(50)}, {'A', 'B'})


class PlatformTest(DbTest):
    def test_daytime_follows_profile_timezone(self):
        at = lambda h: datetime(2026, 11, 9, h, 30, tzinfo=timezone.utc)  # Berlin = UTC+1 in November
        self.assertFalse(rules.in_daytime(PROFILE, at(6)))   # 07:30 Berlin
        self.assertTrue(rules.in_daytime(PROFILE, at(7)))    # 08:30 Berlin
        self.assertTrue(rules.in_daytime(PROFILE, at(20)))   # 21:30 Berlin
        self.assertFalse(rules.in_daytime(PROFILE, at(21)))  # 22:30 Berlin

    def test_linkedin_budget_counts_today_across_campaigns(self):
        p = ledger.upsert_person(self.conn, 'A', self.c)
        rows = [('connect', 'sent', '2026-12-01T09:00:00+00:00'), ('connect', 'sent', '2026-11-30T09:00:00+00:00'),
                ('message', 'sent', '2026-12-01T10:00:00+00:00'), ('search', 'done', '2026-12-01T10:00:00+00:00'),
                ('connect', 'accepted', '2026-12-01T10:00:00+00:00')]
        for kind, status, at in rows:
            self.conn.execute("insert into touches (person_id, channel, kind, status, created_at, campaign) values (?, 'linkedin', ?, ?, ?, 'x')",
                              (p, kind, status, at))
        b = rules.linkedin_budget(self.conn, rules.LINKEDIN_CAPS, PROFILE, datetime(2026, 12, 1, 12, tzinfo=timezone.utc))
        self.assertEqual((b['requests_today'], b['messages_today'], b['searches_today'], b['requests_week']), (19, 29, 24, 78))


    def test_company_slots_ignore_searches_and_dry_runs(self):
        for i in range(5):
            p = ledger.upsert_person(self.conn, f'P{i}', self.c)
            ledger.log_touch(self.conn, p, 'linkedin', 'search', 'done')
            ledger.log_touch(self.conn, p, 'linkedin', 'connect', 'dry_run')
        self.assertEqual(rules.company_slots_left(self.conn, self.c), 5)


class RenderTest(unittest.TestCase):
    PRIMARY = {'name': 'message', 'channel': 'linkedin_message', 'register': 'en', 'variant': None,
               'fallback': 'nodemo', 'fallback_after': '12', 'text': 'Hi {first}, i put it on {site}: {demo_link}\n{sign_off}'}
    NODEMO = {'name': 'nodemo', 'channel': 'linkedin_message', 'register': 'en', 'variant': None,
              'text': 'Hi {first}, with acmebot {site} gets a setter.'}

    def values(self, **fields):
        return rules.template_values({'name': 'Katerina Simonova', 'role': 'CMO'}, {'name': 'Softr', 'host': 'softr.io'},
                                     {'company': fields}, PROFILE, 'en')

    def test_missing_field_blocks_template(self):
        self.assertIsNone(rules.render(self.PRIMARY['text'], self.values()))

    def test_all_filled(self):
        self.assertEqual(rules.render(self.PRIMARY['text'], self.values(demo_link='https://d/1')),
                         'Hi Katerina, i put it on softr.io: https://d/1\nCheers, Max')

    def test_person_field_beats_company_field(self):
        v = rules.template_values({'name': 'A B'}, {'name': 'C'}, {'company': {'hook': 'co'}, 'person': {'hook': 'me'}}, PROFILE)
        self.assertEqual(v['hook'], 'me')

    def test_fallback_after_13_hours(self):
        now = datetime(2026, 12, 1, 13, tzinfo=timezone.utc)
        t, text = rules.choose_template(self.PRIMARY, [self.PRIMARY, self.NODEMO], self.values(),
                                        '2026-12-01T00:00:00+00:00', now)
        self.assertEqual((t['name'], text), ('nodemo', 'Hi Katerina, with acmebot softr.io gets a setter.'))

    def test_no_fallback_before_waiting_time(self):
        now = datetime(2026, 12, 1, 11, tzinfo=timezone.utc)
        self.assertEqual(rules.choose_template(self.PRIMARY, [self.PRIMARY, self.NODEMO], self.values(),
                                               '2026-12-01T00:00:00+00:00', now), (None, None))

    def test_blank_fallback_after_means_no_wait(self):
        primary = dict(self.PRIMARY, fallback_after='')
        t, _ = rules.choose_template(primary, [primary, self.NODEMO], self.values(), '2026-12-01T00:00:00+00:00',
                                     datetime(2026, 12, 1, 1, tzinfo=timezone.utc))
        self.assertEqual(t['name'], 'nodemo')

    def test_primary_wins_when_filled(self):
        t, _ = rules.choose_template(self.PRIMARY, [self.PRIMARY, self.NODEMO], self.values(demo_link='L'),
                                     '2026-12-01T00:00:00+00:00', datetime(2026, 12, 2, tzinfo=timezone.utc))
        self.assertEqual(t['name'], 'message')


class ValidateMessageTest(unittest.TestCase):
    def v(self, text, **kw):
        args = dict(channel='linkedin_note', person_name='Katerina Simonova', company_name='Softr', brands=['acmebot'])
        args.update(kw)
        return rules.validate_message(text, **args)

    def test_valid_message(self):
        self.assertEqual(self.v('Hey Katerina, hab acmebot auf softr gebaut'), [])

    def test_over_limit(self):
        text = 'Hey Katerina, ' + 'x' * 216
        self.assertEqual(len(text), 230)
        self.assertIn('too long for linkedin_note (230 > 200)', self.v(text))

    def test_campaign_char_limits(self):
        self.assertIn('too long for meet (351 > 350)', self.v('x' * 351, channel='meet', char_limits={'meet': 350}))
        self.assertEqual(self.v('x' * 350, channel='meet', char_limits={'meet': 350}), [])

    def test_unfilled_placeholder(self):
        self.assertIn('unfilled placeholder: demo_link', self.v('Hey Katerina, look: {demo_link}'))

    def test_brand_spelling_from_profile(self):
        self.assertIn('brand must be spelled acmebot', self.v('Hey Katerina, Acmebot runs on softr.io'))
        self.assertEqual(self.v('Hey Katerina, see https://Acmebot.ai/x'), [])  # links are not prose

    def test_misspelled_first_name(self):
        self.assertIn('first name misspelled (expected Katerina)', self.v('Hey Katarina'))

    def test_misspelled_company(self):
        self.assertIn('company name misspelled (expected Softr)', self.v('Hey Katerina, bei Sofrt gesehen'))

    def test_formal_greeting_checks_last_name(self):
        self.assertEqual(self.v('Hallo Herr Dr. Simonova, schauen Sie gern rein'), [])
        self.assertIn('last name misspelled (expected Simonova)', self.v('Hallo Frau Simonowa, schauen Sie gern rein'))

    def test_company_domain_is_not_a_misspelling(self):
        for company, domain in (('Softr', 'softr.io'), ('Watt Footprint', 'wattfootprint.com'), ('Ponte Finance PLC', 'ponte.finance'),
                                ('New Mall Media', 'newmallmedia.com'), ('Contents', 'contents.com')):
            self.assertEqual(self.v(f'Hi Katerina, i put it on {domain}', company_name=company), [], company)

    def test_misspelled_multiword_company_still_caught(self):
        self.assertIn('company name misspelled (expected Watt Footprint)',
                      self.v('Hi Katerina, bei Wat Footprint gesehen', company_name='Watt Footprint'))

    def test_invented_referral(self):
        self.assertIn('referral claim without a recorded referral', self.v('Hey Katerina, Boris hat dich empfohlen'))
        self.assertEqual(self.v('Hey Katerina, Boris hat dich empfohlen', referral_recorded=True), [])


if __name__ == '__main__':
    unittest.main()
