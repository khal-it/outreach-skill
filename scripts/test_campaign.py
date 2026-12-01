import os, re, shutil, sys, tempfile, unittest
from datetime import datetime, timezone
from unittest import mock
sys.path.insert(0, os.path.dirname(__file__))
import campaign, ledger

TEMPLATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'campaign-template')
PROFILE = """---
sender_name: Max Muster
sender_first: Max
sign_off_en: Cheers, Max
sign_off_du: LG Max
timezone: Europe/Berlin
daytime_hours: 08-22
night_hours: 23-06
notification_email: max@example.com
brands: acmebot
voice_card: voice/card.md
---
"""


class HomeBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = self.dir.name
        self.env = mock.patch.dict(os.environ, {'OUTREACH_HOME': self.home}); self.env.start()

    def tearDown(self):
        self.env.stop(); self.dir.cleanup()

    def write(self, rel, text):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w').write(text)

    def copy_template(self, name):
        dst = os.path.join(self.home, 'campaigns', name)
        shutil.copytree(TEMPLATE, dst)
        p = os.path.join(dst, 'campaign.md')
        text = open(p).read()
        open(p, 'w').write(text.replace('name: my-campaign', f'name: {name}', 1))
        return dst

    def setting(self, name, line):
        p = os.path.join(self.home, 'campaigns', name, 'campaign.md')
        text, key = open(p).read(), line.split(':')[0]
        if re.search(rf'^{key}:.*$', text, re.M):
            text = re.sub(rf'^{key}:.*$', lambda m: line, text, count=1, flags=re.M)
        else:
            text = text.replace('---\n', f'---\n{line}\n', 1)
        open(p, 'w').write(text)


class CampaignTest(HomeBase):
    def test_missing_profile_means_setup_needed(self):
        with self.assertRaisesRegex(campaign.SetupError, 'setup needed'):
            campaign.check()

    def test_no_active_campaign(self):
        self.write('profile.md', PROFILE)
        with self.assertRaisesRegex(campaign.SetupError, 'no active campaign'):
            campaign.check()

    def test_active_campaign_folder_missing(self):
        self.write('profile.md', PROFILE); self.write('ACTIVE', 'gone\n')
        with self.assertRaisesRegex(campaign.SetupError, 'gone has no campaigns/gone/campaign.md'):
            campaign.check()

    def test_copied_template_loads_with_only_the_name_changed(self):
        self.write('profile.md', PROFILE); self.write('ACTIVE', 'cold-q1\n')
        self.copy_template('cold-q1')
        profile, camp = campaign.check()
        self.assertEqual(profile['brands'], ['acmebot'])
        self.assertEqual(camp['steps'], {'connect': 'on', 'message': 'on', 'follow_up': 'on'})
        self.assertEqual((camp['channels'], camp['user_steps']), (['linkedin'], []))
        self.assertEqual(sorted({t['name'] for t in camp['templates']}), ['connect_note', 'message'])

    def test_user_step_named_like_core_step_is_refused(self):
        self.copy_template('c')
        self.write('steps/follow-up/step.md', 'x')
        self.setting('c', 'user_steps: follow-up')
        with self.assertRaisesRegex(campaign.SetupError, 'named like a core step'):
            campaign.load_campaign('c')

    def test_user_step_needs_its_folder(self):
        self.copy_template('c')
        self.setting('c', 'user_steps: create-demo')
        with self.assertRaisesRegex(campaign.SetupError, 'steps/create-demo/step.md'):
            campaign.load_campaign('c')
        self.write('steps/create-demo/step.md', 'x')
        self.assertEqual(campaign.load_campaign('c')['user_steps'], ['create-demo'])

    def test_caps_may_be_lowered_not_raised(self):
        self.copy_template('c')
        self.setting('c', 'linkedin_requests_per_day: 10')
        self.assertEqual(campaign.load_campaign('c')['linkedin_caps']['requests_per_day'], 10)
        self.setting('c', 'linkedin_messages_per_day: 31')
        with self.assertRaisesRegex(campaign.SetupError, 'above the core limit'):
            campaign.load_campaign('c')

    def test_bad_number_is_a_setup_error(self):
        self.copy_template('c')
        self.setting('c', 'min_interactions: two')
        with open(os.path.join(self.home, 'ACTIVE'), 'w') as f: f.write('c')
        with open(os.path.join(self.home, 'profile.md'), 'w') as f: f.write(PROFILE)
        with self.assertRaisesRegex(campaign.SetupError, 'campaign c: .*two'):
            campaign.check(home=self.home)

    def test_recipe_adds_channel_and_char_limits(self):
        folder = self.copy_template('c')
        self.setting('c', 'channels: linkedin, eventapp')
        with self.assertRaisesRegex(campaign.SetupError, 'unknown: eventapp'):
            campaign.load_campaign('c')
        self.write(os.path.join(folder, 'channels', 'eventapp.md'), '---\nchar_limits: meet=350, eventapp_note=200\n---\n# recipe\n')
        camp = campaign.load_campaign('c')
        self.assertEqual((camp['char_limits']['meet'], camp['char_limits']['linkedin_note']), (350, 200))

    def test_roles_narrow_the_queue(self):
        self.write('profile.md', PROFILE); self.write('ACTIVE', 'c\n')
        self.copy_template('c')
        conn = ledger.connect()
        co = ledger.upsert_company(conn, 'X', 'x.com')
        cmo = ledger.upsert_person(conn, 'A', co, role='CMO')
        cto = ledger.upsert_person(conn, 'B', co, role='CTO')
        ledger.upsert_person(conn, 'C', co, role='Account Executive')
        ids = lambda: [p['id'] for p in campaign.queue_for(conn, 'connect', campaign.load_campaign('c'))]
        self.assertEqual(len(ids()), 3)                       # template default: any role
        self.setting('c', 'roles: decision_maker')
        self.assertEqual(ids(), [cmo, cto])
        self.setting('c', r'roles: \b(cmo|head of (marketing|sales))\b')
        self.assertEqual(ids(), [cmo])
        self.setting('c', 'roles: (unclosed')
        with self.assertRaisesRegex(campaign.SetupError, 'not a valid pattern'):
            campaign.load_campaign('c')
        conn.close()

    def test_switch_values(self):
        self.copy_template('c')
        self.setting('c', 'connect: maybe')
        with self.assertRaisesRegex(campaign.SetupError, 'on or off'):
            campaign.load_campaign('c')

    def test_archive_is_ignored_and_fallback_must_exist(self):
        self.write('m.md', '## message\nchannel: linkedin_message\nfallback: nodemo\nfallback_after: 12\n\nHi {first}\n\n'
                           '# Archive\n\n## nodemo\nchannel: linkedin_message\n\nold\n')
        with self.assertRaisesRegex(campaign.SetupError, 'unknown template nodemo'):
            campaign.load_templates(os.path.join(self.home, 'm.md'))


class RenderForTest(HomeBase):
    def setUp(self):
        super().setUp()
        self.write('profile.md', PROFILE); self.write('ACTIVE', 'c\n')
        folder = self.copy_template('c')
        open(os.path.join(folder, 'messages.md'), 'w').write(
            '## message\nchannel: linkedin_message\nregister: en\napproved: 2026-12-01\nvariant: A\nfallback: nodemo\nfallback_after: 12\n\n'
            'Hi {first}, demo for {Company}: {demo_link}\n{sign_off}\n\n'
            '## message\nchannel: linkedin_message\nregister: en\napproved: 2026-12-01\nvariant: B\nfallback: nodemo\nfallback_after: 12\n\n'
            'Hi {first}, question first. {demo_link}\n{sign_off}\n\n'
            '## nodemo\nchannel: linkedin_message\nregister: en\napproved: 2026-12-01\n\nHi {first}, with acmebot {site} gets a setter.\n\n'
            '## email\nchannel: email\nregister: en\napproved: 2026-12-01\nsubject: acmebot on {site}\n\nHi {first}, see {site}.\n')
        self.profile, self.camp = campaign.check()
        self.conn = ledger.connect()
        self.co = ledger.upsert_company(self.conn, 'Softr', 'softr.io')
        self.p = ledger.upsert_person(self.conn, 'Katerina Simonova', self.co, formality='en')

    def tearDown(self):
        self.conn.close(); super().tearDown()

    def render(self, name='message', now=None):
        return campaign.render_for(self.conn, self.p, name, self.profile, self.camp, now)

    def test_unfilled_until_field_set(self):
        out = self.render()
        self.assertEqual((out['ok'], out['reason']), (False, 'unfilled placeholder: demo_link'))
        ledger.set_field(self.conn, 'company', self.co, 'demo_link', 'https://d/1')
        out = self.render()
        self.assertTrue(out['ok'], out)
        self.assertIn('https://d/1', out['text'])
        self.assertTrue(out['text'].endswith('Cheers, Max'))

    def test_variant_is_stable(self):
        ledger.set_field(self.conn, 'company', self.co, 'demo_link', 'L')
        first = self.render()['variant']
        self.assertEqual(self.conn.execute('select variant from people where id=?', (self.p,)).fetchone()[0], first)
        self.assertEqual({self.render()['variant'] for _ in range(3)}, {first})

    def test_fallback_after_accept(self):
        self.conn.execute("insert into touches (person_id, channel, kind, status, created_at) values (?, 'linkedin', 'connect', 'accepted', '2026-12-01T00:00:00+00:00')", (self.p,))
        self.assertFalse(self.render(now=datetime(2026, 12, 1, 11, tzinfo=timezone.utc))['ok'])
        out = self.render(now=datetime(2026, 12, 1, 13, tzinfo=timezone.utc))
        self.assertEqual((out['ok'], out['template'], out['text']), (True, 'nodemo', 'Hi Katerina, with acmebot softr.io gets a setter.'))

    def test_fallback_without_accept_counts_from_added(self):
        email = {'name': 'email', 'channel': 'email', 'register': 'en', 'variant': None, 'approved': '2026-12-01',
                 'fallback': 'nodemo', 'fallback_after': '12', 'text': 'Hi {first}, {demo_link}'}
        camp = dict(self.camp, templates=[email] + [t for t in self.camp['templates'] if t['name'] == 'nodemo'])
        self.conn.execute("update people set created_at='2026-12-01T00:00:00+00:00' where id=?", (self.p,))
        render = lambda h: campaign.render_for(self.conn, self.p, 'email', self.profile, camp,
                                               datetime(2026, 12, 1, h, tzinfo=timezone.utc))
        self.assertFalse(render(11)['ok'])
        self.assertEqual(render(13)['template'], 'nodemo')

    def test_placeholder_website_does_not_fill_site(self):
        co = ledger.upsert_company(self.conn, 'Flow', 'unknown-flow')
        q = ledger.upsert_person(self.conn, 'Ann Lee', co, formality='en')
        out = campaign.render_for(self.conn, q, 'email', self.profile, self.camp)
        self.assertEqual(out['reason'], 'unfilled placeholder: site')

    def test_register_from_language(self):
        q = ledger.upsert_person(self.conn, 'Jonas Weber', self.co, language='de')
        out = campaign.render_for(self.conn, q, 'email', self.profile, self.camp)
        self.assertEqual(out['reason'], 'no template email for register du')

    def test_email_subject(self):
        out = self.render('email')
        self.assertEqual((out['ok'], out['subject']), (True, 'acmebot on softr.io'))

    def test_unapproved_template_is_not_sent(self):
        out = campaign.render_for(self.conn, self.p, 'connect_note', self.profile,
                                  campaign.load_campaign('c') | {'templates': campaign.load_templates(
                                      os.path.join(TEMPLATE, 'messages.md'))})
        self.assertFalse(out['ok'])
        self.assertIn('template connect_note not approved', out['errors'])
        self.assertTrue(out['text'].startswith('Hi Katerina'))  # text still there for the approval queue

    def test_validate_free_text(self):
        out = campaign.validate_for(self.conn, self.p, 'linkedin_message', 'Hi Katarina, Acmebot update', self.profile, self.camp)
        self.assertEqual(out['errors'], ['first name misspelled (expected Katerina)', 'brand must be spelled acmebot'])


if __name__ == '__main__':
    unittest.main()
