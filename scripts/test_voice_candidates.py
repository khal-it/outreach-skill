import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(__file__))
import voice_candidates as vc

OLD = 'Hi Lena, passt mir gut. Dann sehen wir uns Donnerstag um 15 Uhr im Büro.'
NEW = 'Hi Lena, klingt gut. Ich schick dir morgen die Unterlagen für das Projekt.'


class VoiceCandidatesTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def write(self, name, content):
        p = os.path.join(self.dir.name, name)
        open(p, 'w', encoding='utf-8').write(content if isinstance(content, str) else json.dumps(content))
        return p

    def test_date_filter(self):
        mail = self.write('m.json', [{'from': 'max@example.com', 'date': '2021-03-04T10:00:00Z', 'text': OLD},
                                     {'from': 'max@example.com', 'date': '2023-01-05T10:00:00Z', 'text': NEW},
                                     {'from': 'other@example.com', 'date': '2021-03-04', 'text': OLD + ' x'}])
        items, skipped = vc.collect(own_emails=['Max@example.com'], mail=[mail])
        self.assertEqual([(d, t) for _, d, t in items], [('2021-03-04', OLD)])
        self.assertEqual(skipped, 1)
        items, _ = vc.collect(own_emails=['max@example.com'], mail=[mail], allow_after=True)
        self.assertEqual(len(items), 2)

    def test_from_header_with_display_name(self):
        mail = self.write('m.json', [{'from': 'Max Muster <Max@example.com>', 'date': '2021-03-04', 'text': OLD}])
        items, _ = vc.collect(own_emails=['max@example.com'], mail=[mail])
        self.assertEqual([t for _, _, t in items], [OLD])

    def test_iban_and_links_are_filtered(self):
        mail = self.write('m.json', [
            {'from': 'max@example.com', 'date': '2021-01-01', 'text': 'Bitte überweis es auf DE89 3704 0044 0532 0130 00, danke dir.'},
            {'from': 'max@example.com', 'date': '2021-01-01', 'text': 'Meine IBAN hast du ja schon von letzter Woche, oder?'},
            {'from': 'max@example.com', 'date': '2021-01-01', 'text': 'Schau mal hier rein: https://example.com/doc das passt.'},
            {'from': 'max@example.com', 'date': '2021-01-01', 'text': OLD}])
        items, _ = vc.collect(own_emails=['max@example.com'], mail=[mail])
        self.assertEqual([t for _, _, t in items], [OLD])

    def test_quotes_and_signature_removed(self):
        mail = self.write('m.json', [{'from': 'max@example.com', 'date': '2021-01-01',
                                      'text': OLD + '\nMax Muster\nFreelance Designer\nOn 3 Mar 2021, at 10:00, Lena wrote: hi'}])
        items, _ = vc.collect(own_emails=['max@example.com'], own_names=['Max Muster'], mail=[mail])
        self.assertEqual(items[0][2], OLD)

    def test_linkedin_source(self):
        csv_path = self.write('messages.csv',
                              'CONVERSATION ID,CONVERSATION TITLE,FROM,SENDER PROFILE URL,TO,DATE,SUBJECT,CONTENT,FOLDER\n'
                              f'1,,Max Muster,u,Lena,2021-05-04 10:22:33 UTC,,"{OLD} Bis dann!",INBOX\n'
                              f'1,,Lena Berg,u,Max Muster,2021-05-04 10:30:00 UTC,,"{OLD} Lena hier.",INBOX\n'
                              f'2,,Max Muster,u,Tom,2023-02-01 09:00:00 UTC,,"{NEW} Danke dir!",INBOX\n')
        items, skipped = vc.collect(own_names=['Max Muster'], linkedin=[csv_path])
        self.assertEqual([(s, d) for s, d, _ in items], [('linkedin', '2021-05-04')])
        self.assertEqual(skipped, 1)

    def test_whatsapp_source(self):
        chat = self.write('_chat.txt', f'[04.03.21, 10:00:01] Max Muster: {OLD} Bis dann.\n[04.03.21, 10:01:00] Lena: ok\n')
        items, _ = vc.collect(own_names=['Max Muster'], whatsapp=[chat])
        self.assertEqual([(s, d) for s, d, _ in items], [('whatsapp', '2021-03-04')])

    def test_output_lands_in_outreach_home(self):
        mail = self.write('m.json', [{'from': 'max@example.com', 'date': '2021-01-01', 'text': OLD}])
        home = os.path.join(self.dir.name, 'home')
        with mock.patch.dict(os.environ, {'OUTREACH_HOME': home}):
            vc.main(['--own-email', 'max@example.com', '--mail', mail])
        out = open(os.path.join(home, 'voice', 'candidates.md'), encoding='utf-8').read()
        self.assertIn(f'1. [mail 2021-01-01] {OLD}', out)


if __name__ == '__main__':
    unittest.main()
