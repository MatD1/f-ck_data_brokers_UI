"""Tests for the local web UI.

Run with:  python -m unittest -v test_fdb_ui

Everything uses temporary folders, made-up brokers and mocked mail servers.
Nothing is sent and nothing is downloaded.
"""
import contextlib
import http.client
import io
import json
import logging
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import fuck_data_brokers as fdb
import fdb_ui
import fdb_ui_service


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        os.environ['FDB_HOME'] = self.folder.name
        self.addCleanup(lambda: os.environ.pop('FDB_HOME', None))
        for key in ('FDB_SMTP_HOST', 'FDB_SMTP_PORT', 'FDB_SMTP_USER', 'FDB_SMTP_PASS', 'FDB_IMAP_HOST'):
            os.environ.pop(key, None)
            self.addCleanup(lambda key=key: os.environ.pop(key, None))
        self.service = fdb_ui_service.UiService(offline=True)

    def person(self, place='california'):
        return self.service.save_profile({
            'name': 'Avery Exampleton',
            'email': 'avery@example.com',
            'city': 'Sampleville',
            'region': 'CA',
            'country': 'USA',
            'place': place,
        })

    def add(self, name='Example Broker', email='privacy@broker.example.com', website='https://broker.example.com'):
        return self.service.add_broker({'name': name, 'email': email, 'website': website})['key']

    def generate(self, **kwargs):
        options = {'limit': 1, 'match': ''}
        options.update(kwargs)
        return self.service.generate(options)

    def test_profile_is_stored_only_through_the_cli_schema(self):
        self.person()
        state = fdb.load()
        self.assertEqual(sorted(state['profile']), ['city', 'country', 'email', 'name', 'place', 'region'])
        self.assertEqual(state['profile']['name'], 'Avery Exampleton')
        with self.assertRaises(fdb.Oops):
            self.service.save_profile({'name': 'Avery', 'email': 'avery@example.com', 'city': '', 'region': '', 'country': '', 'place': 'california'})
        self.assertEqual(fdb.load()['profile']['name'], 'Avery Exampleton')

    def test_dashboard_counts_and_next_actions(self):
        self.person()
        self.add('Alpha Data', 'privacy@alpha.example.com')
        self.add('Beta Data', 'privacy@beta.example.com')
        made = self.generate(limit=2)['letters']
        self.assertEqual(len(made), 2)
        draft = self.service.get_request(made[0]['ref'])
        self.assertEqual(draft['state'], 'draft')
        self.assertTrue(draft['can_edit'])
        self.service.mark_sent({'refs': [made[0]['ref']]})
        sent = self.service.get_request(made[0]['ref'])
        self.assertEqual(sent['state'], 'sent')
        self.assertFalse(sent['can_edit'])
        stats = self.service.dashboard()['stats']
        self.assertEqual(stats['letters_total'], 2)
        self.assertEqual(stats['sent_total'], 1)
        self.assertEqual(stats['awaiting_reply'], 1)
        self.assertEqual(stats['letters_draft'], 1)
        self.assertEqual(stats['done_declared'], 0)

    def test_edit_draft_only_before_sending_and_rewrite_the_eml(self):
        self.person()
        self.add()
        ref = self.generate()['letters'][0]['ref']
        edited = self.service.edit_draft(ref, {'subject': 'Custom subject', 'body': 'Custom body'})
        self.assertEqual(edited['subject'], 'Custom subject')
        self.assertIn('Letter edited in the UI.', '\n'.join(edited['log']))
        self.assertTrue(Path(fdb.load()['requests'][ref]['draft']).exists())
        self.service.mark_sent({'refs': [ref]})
        with self.assertRaises(fdb_ui_service.UiError):
            self.service.edit_draft(ref, {'subject': 'Nope', 'body': 'Nope'})

    def test_skip_one_key_does_not_skip_a_similar_name(self):
        self.person()
        first = self.add('Example Broker', 'privacy@one.example.com')
        second = self.add('Example Broker 7', 'privacy@seven.example.com')
        self.generate(limit=2)
        result = self.service.skip_brokers({'keys': [first], 'confirm': True})
        self.assertEqual(result['brokers'], ['Example Broker'])
        state = fdb.load()
        self.assertIn(first, state['skip'])
        self.assertNotIn(second, state['skip'])
        self.assertEqual([r['broker'] for r in state['requests'].values()], [second])
        self.service.skip_brokers({'keys': [first], 'undo': True})
        self.assertNotIn(first, fdb.load()['skip'])

    def test_reply_classification_answer_and_final_notice(self):
        self.person()
        self.add()
        ref = self.generate()['letters'][0]['ref']
        self.service.mark_sent({'refs': [ref]})
        preview = self.service.classify_reply({'ref': ref, 'text': 'Please send a copy of your passport.'})
        self.assertEqual(preview['kind'], 'wants_id')
        self.assertTrue(preview['can_apply'])
        first = self.service.apply_reply({'ref': ref, 'text': 'Please send a copy of your passport.'})
        self.assertEqual(first['kind'], 'wants_id')
        self.assertEqual(first['request']['state'], 'answered')
        self.assertEqual(first['answer']['kind'], 'wants_id')
        second = self.service.apply_reply({'ref': ref, 'text': 'We still require your photo ID.'})
        self.assertEqual(second['request']['state'], 'refused')
        self.assertEqual(second['answer']['kind'], 'final_notice')
        self.assertTrue(second['notice_date'])
        self.assertIn('mise en demeure', ' '.join(second['warnings']).lower())
        self.assertEqual(self.service.chase()['complaints'], [], 'the seven-day notice is still running')

    def test_form_only_broker_is_not_sent_an_email_reminder(self):
        self.person()
        self.add('Form Only', 'privacy@form.example.com')
        state = fdb.load()
        state['brokers']['me-form'] = {
            'name': 'Form Only',
            'email': '',
            'website': 'https://form.example.com',
            'rights_url': 'https://form.example.com/privacy',
            'source': 'added by you',
        }
        fdb.save(state)
        made = self.service.forms_generate({'limit': 5})
        self.assertGreaterEqual(made['written'], 1)
        form = next(item for item in made['items'] if item['broker'] == 'Form Only')
        self.service.mark_sent({'refs': [form['ref']]})
        state = fdb.load()
        state['requests'][form['ref']]['due_at'] = fdb.now() - 1
        fdb.save(state)
        chased = self.service.chase()
        self.assertEqual(chased['counts']['reminders'], 0)
        self.assertGreaterEqual(chased['suppressed_no_email'], 1)

    def test_noid_moves_to_id_wall_without_email(self):
        self.person()
        state = fdb.load()
        state['brokers']['me-wall'] = {
            'name': 'Wall Broker',
            'email': '',
            'website': 'https://wall.example.com',
            'rights_url': 'https://wall.example.com/form',
            'source': 'added by you',
        }
        fdb.save(state)
        made = self.service.forms_generate({'limit': 5})
        form = next(item for item in made['items'] if item['broker'] == 'Wall Broker')
        result = self.service.noid(form['ref'])
        self.assertEqual(result['request']['state'], 'id_wall')
        self.assertIn('California Privacy Protection Agency', result['meaning'])

    def test_teach_changes_future_classification(self):
        self.person()
        self.add()
        ref = self.generate()['letters'][0]['ref']
        self.service.mark_sent({'refs': [ref]})
        self.assertEqual(self.service.classify_reply({'ref': ref, 'text': 'Your file is in the purge queue.'})['kind'], 'unclear')
        self.service.teach({'kind': 'received', 'phrase': 'in the purge queue'})
        self.assertEqual(self.service.classify_reply({'ref': ref, 'text': 'Your file is in the purge queue.'})['kind'], 'received')
        self.assertEqual(self.service.learned()['counts']['state'], 1)

    def test_offline_import_uses_the_bundled_list_without_network(self):
        with mock.patch.object(fdb.urllib.request, 'urlopen', side_effect=OSError('offline')):
            result = self.service.import_brokers({'mode': 'bundled'})
        self.assertIn('liste livrée', result['from'])
        self.assertGreater(result['total'], 100)
        self.assertGreater(len(fdb.load()['brokers']), 100)

    def test_online_import_is_refused_in_offline_mode(self):
        with self.assertRaises(fdb_ui_service.UiError):
            self.service.import_brokers({'mode': 'live'})

    def test_state_is_one_plain_file_and_pages_live_in_outbox(self):
        self.person()
        self.add()
        self.generate()
        files = [item.name for item in Path(self.folder.name).iterdir() if item.is_file()]
        self.assertEqual(files, ['state.json'])
        self.assertTrue((Path(self.folder.name) / 'outbox').is_dir())

    def test_cli_and_ui_read_the_same_state(self):
        state = fdb.load()
        fdb.set_profile(state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        fdb.add_broker(state, 'CLI Broker', 'privacy@cli.example.com')
        made = fdb.prepare(state, 1)
        fdb.save(state)
        ref = made[0]['ref']
        self.assertEqual(self.service.get_request(ref)['state'], 'draft')
        self.service.save_profile({'name': 'Avery Exampleton', 'email': 'avery@example.com', 'city': 'New City', 'region': 'CA', 'country': 'USA', 'place': 'california'})
        self.assertEqual(fdb.load()['profile']['city'], 'New City')
        state = fdb.load()
        fdb.mark_sent(state, [ref])
        fdb.save(state)
        self.assertEqual(self.service.get_request(ref)['state'], 'sent')

    def test_export_contains_the_same_state(self):
        self.person()
        exported = json.loads(self.service.export_state())
        self.assertEqual(exported, fdb.load())

    def test_australian_directory_and_batch_parity(self):
        self.person('australia')
        manual = self.add()
        self.service.import_brokers({'mode': 'bundled'})
        listing = self.service.list_brokers({'jurisdiction': 'profile'})
        self.assertEqual(listing['matching'], 7)
        self.assertTrue(all(row['only'] == ['australia'] and row['evidence'].startswith('https://')
                            for row in listing['items']))
        self.assertEqual(self.service.list_brokers({'jurisdiction': 'unverified', 'q': 'Example Broker'})['items'][0]['key'], manual)
        self.assertEqual(self.generate(match='Example Broker', broker_key=manual, confirm_unverified='true')['written'], 0)
        for forms, match, expected in [(False, '', 3), (True, 'smrtr', 1), (True, '', 3)]:
            options = dict(limit=100, forms=forms, match=match)
            preview = self.service.preview_generate(options)['items']
            self.assertEqual(len(preview), expected)
            if not forms:
                entries = json.loads(fdb.MORE_LIST.read_text(encoding='utf-8'))['brokers']
                names = {'Data Solutions Australia', 'List Factory', 'Lead Lists'}
                self.assertEqual({item['name'] for item in preview}, names)
                self.assertEqual({item['email'] for item in preview},
                                 {entry['email'] for entry in entries if entry['name'] in names})
            made = self.generate(**options)['letters']
            self.assertEqual([row['name'] for row in preview], [row['broker'] for row in made])
            if forms:
                self.assertTrue(all(row['form_url'].startswith('https://') and not row['to'] for row in made))
        before = fdb.load()
        self.service.import_brokers({'mode': 'bundled'})
        after = fdb.load()
        self.assertEqual(before['requests'], after['requests'])
        self.assertEqual(before['brokers'][manual], after['brokers'][manual])
        self.assertEqual(before['profile'], after['profile'])
        self.assertEqual(self.generate()['written'], 0)

    def test_australian_scheduled_defaults_and_mcp_selection(self):
        self.person('australia')
        key = self.add()
        self.service.routine({})
        requests = fdb.load()['requests']
        self.assertEqual(len(requests), 7)
        self.assertTrue(all(r['broker'].startswith('more-au-') for r in requests.values()))
        self.assertEqual(fdb.call_tool('fdb_write_letters', {'match': 'Example Broker'})['written'], 0)
        self.assertEqual(fdb.call_tool('fdb_write_letters', {'broker_key': key, 'confirm_unverified': True})['written'], 1)

    def test_held_draft_review_is_bound_to_current_address(self):
        self.person()
        key = self.add()
        ref = self.generate()['letters'][0]['ref']
        self.person('australia')
        request = fdb.load()['requests'][ref]
        path = Path(request['draft'])
        original = path.read_bytes()
        item = self.service.send_view()['items'][0]
        self.assertEqual(item['hold'], 'unverified')
        self.assertFalse(item['sendable'])
        self.assertFalse(item['mailto'])
        self.assertFalse(self.service.get_request(ref)['gmail_url'])
        approval = dict(ref=ref, broker_key=key, to=item['to'], confirm=True)
        for invalid in (dict(confirm='true'), dict(broker_key='other'), dict(ref='other')):
            with self.assertRaises(fdb_ui_service.UiError):
                self.service.authorise_draft({**approval, **invalid})
        self.service.authorise_draft(approval)
        self.assertTrue(self.service.send_view()['items'][0]['sendable'])
        self.service.store.mutate(lambda state: state['brokers'][key].update(email='new@example.com'))
        changed = self.service.send_view()['items'][0]
        self.assertEqual(changed['hold'], 'changed')
        with self.assertRaises(fdb_ui_service.UiError):
            self.service.authorise_draft(approval)
        with mock.patch.object(fdb, 'smtp_send') as sender:
            self.assertEqual(fdb.send_all(fdb.load()), [])
            sender.assert_not_called()
        self.service.authorise_draft(dict(approval, to=changed['to']))
        self.assertTrue(self.service.send_view()['items'][0]['sendable'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(fdb.load()['requests'][ref]['body'], request['body'])

    def test_australian_profile_letter_and_regulator(self):
        result = self.service.save_profile({
            'name': 'Avery Exampleton', 'email': 'avery@example.com',
            'city': 'Sydney', 'region': 'NSW', 'country': 'Australia',
            'place': 'australia',
        })
        self.assertEqual(result['profile']['law'], 'au_privacy')
        self.assertEqual(result['profile']['deadline_days'], 30)
        key = self.add()
        self.assertEqual(self.generate(broker_key=key)['written'], 0)
        self.assertEqual(self.generate(confirm_unverified=True)['written'], 0)
        ref = self.generate(broker_key=key, confirm_unverified=True)['letters'][0]['ref']
        request = self.service.get_request(ref)
        self.assertIn('suppression', request['body'])
        self.assertNotIn(fdb.BROKER_ASK, request['body'])
        self.assertEqual(request['law'], 'au_privacy')
        self.assertIn('Privacy Act 1988', request['body'])
        self.assertIn('7.6', request['body'])
        self.assertIn('11.2', request['body'])
        self.assertIn('OAIC', request['regulator']['label'])
        self.assertIn('oaic.gov.au', request['regulator']['how'])
        self.assertEqual(request['deadline_days'], 30)

    def test_swiss_nldp_profile_and_letter(self):
        result = self.service.save_profile({
            'name': 'Avery Exampleton', 'email': 'avery@example.com',
            'city': 'Geneva', 'region': 'GE', 'country': 'Switzerland',
            'place': 'switzerland',
        })
        self.assertEqual(result['profile']['law'], 'nldp')
        self.add()
        ref = self.generate()['letters'][0]['ref']
        request = self.service.get_request(ref)
        self.assertEqual(request['law'], 'nldp')
        self.assertIn('Article 32(1)', request['body'])
        self.assertIn('FADP/nLPD', request['body'])
        self.assertIn('FDPIC', request['regulator']['label'])
        self.assertEqual(request['deadline_days'], 30)

    def test_edit_and_remove_a_queued_follow_up(self):
        self.person()
        self.add()
        ref = self.generate()['letters'][0]['ref']
        self.service.mark_sent({'refs': [ref]})
        self.service.apply_reply({'ref': ref, 'text': 'Please send a copy of your passport.'})
        items = self.service.send_view()['items']
        item = next(entry for entry in items if entry['label'] == 'answer-wants_id')
        edited = self.service.edit_mail(ref, item['label'], {'subject': 'Edited subject', 'body': 'Edited body'})
        self.assertEqual(edited['subject'], 'Edited subject')
        self.assertEqual(next(entry for entry in self.service.send_view()['items'] if entry['label'] == 'answer-wants_id')['body'], 'Edited body')
        result = self.service.remove_mail(ref, item['label'])
        self.assertEqual(result['remaining'], 0)
        self.assertEqual(fdb.load().get('mail', []), [])
        self.assertTrue((Path(self.folder.name) / 'outbox' / 'backups').is_dir())

    def test_manual_form_complaint_after_silence(self):
        self.person()
        state = fdb.load()
        state['brokers']['me-form'] = {
            'name': 'Form Silence',
            'email': '',
            'website': 'https://form.example.com',
            'rights_url': 'https://form.example.com/privacy',
            'source': 'added by you',
        }
        fdb.save(state)
        made = self.service.forms_generate({'limit': 5})
        form = next(item for item in made['items'] if item['broker'] == 'Form Silence')
        self.service.mark_sent({'refs': [form['ref']]})
        state = fdb.load()
        state['requests'][form['ref']]['due_at'] = fdb.now() - (fdb.SILENCE_DAYS + 1) * fdb.DAY
        fdb.save(state)
        chased = self.service.chase()
        manual = [item for item in chased['complaints'] if item.get('manual')]
        self.assertEqual(len(manual), 1)
        self.assertIn('formulaire', manual[0]['why_fr'].lower())
        self.assertGreaterEqual(self.service.dashboard()['stats']['complaints_ready'], 1)
        self.assertEqual(chased['counts']['reminders'], 0)

    def test_routine_notes_omit_exception_details(self):
        self.person()
        with mock.patch.object(self.service, '_import_bundled', side_effect=OSError('private test path')):
            self.assertEqual(self.service.routine({})['notes'], ['Could not import the bundled list.'])
        self.service.offline = False
        with mock.patch.object(fdb, 'load_brokers', side_effect=OSError('private test path')):
            self.assertEqual(self.service.routine({})['notes'], ['Could not refresh the list.'])

    def test_backup_is_local_and_state_root_stays_clean(self):
        self.person()
        result = self.service.state_backup()
        backup = Path(self.folder.name) / 'outbox' / 'backups' / result['filename']
        self.assertTrue(backup.is_file())
        self.assertIn('backups', result)
        self.assertEqual([item.name for item in Path(self.folder.name).iterdir() if item.is_file()], ['state.json'])
        self.service.add_broker({'name': 'Backup Broker', 'email': 'privacy@backup.example.com'})
        self.service.skip_brokers({'keys': [next(key for key in fdb.load()['brokers'] if key.startswith('me-'))], 'confirm': True})
        self.assertGreaterEqual(self.service.meta()['backups']['count'], 2)

    def test_inbox_uses_the_cli_and_never_saves_the_password(self):
        self.person()
        self.add()
        ref = self.generate()['letters'][0]['ref']
        self.service.mark_sent({'refs': [ref]})
        password = secrets.token_hex(10)
        service = fdb_ui_service.UiService(offline=False)
        seen = {}

        def fake_inbox(state, password=None, connect=None):
            seen['password'] = password
            state.setdefault('read', []).append('<message@example.com>')
            return [{'ref': ref, 'broker': 'Example Broker', 'kind': 'done', 'meaning': 'done', 'answer': None}]

        with mock.patch.dict(os.environ, {'FDB_IMAP_HOST': 'imap.example.com'}, clear=False), \
                mock.patch.object(fdb, 'inbox', fake_inbox):
            self.assertTrue(service.inbox_view()['imap']['known'])
            result = service.inbox({'password': password, 'confirm': True})
        self.assertEqual(result['messages'][0]['kind_label'], 'Suppression déclarée')
        self.assertEqual(seen['password'], password)
        self.assertIn('<message@example.com>', fdb.load()['read'])
        self.assertNotIn(password, Path(self.folder.name, 'state.json').read_text(encoding='utf-8'))
        with self.assertRaises(fdb_ui_service.UiError):
            self.service.inbox({'password': password})


class SchedulerCase(unittest.TestCase):
    def test_scheduled_routine_never_sends_and_uses_the_limit(self):
        class FakeService:
            def __init__(self):
                self.calls = []

            def routine(self, data):
                self.calls.append(data)
                return {'new_brokers': 1, 'letters_written': 2, 'forms_waiting': 0,
                        'reminders_written': 0, 'complaints_ready': 0, 'waiting_to_send': 2}

        service = FakeService()
        logger = logging.getLogger('fdb_ui_test_scheduler')
        logger.addHandler(logging.NullHandler())
        scheduler = fdb_ui.AutoScheduler(service, 60, 7, 0, logger)
        scheduler.start()
        deadline = time.time() + 2
        while not service.calls and time.time() < deadline:
            time.sleep(0.02)
        scheduler.stop()
        scheduler.join(timeout=2)
        self.assertEqual(service.calls, [{'limit': 7}])
        self.assertEqual(scheduler.last_result['letters_written'], 2)
        self.assertEqual(scheduler.last_error, '')
        self.assertTrue(scheduler.info()['enabled'])


class HttpCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        os.environ['FDB_HOME'] = self.folder.name
        self.addCleanup(lambda: os.environ.pop('FDB_HOME', None))
        self.service = fdb_ui_service.UiService(offline=True)
        self.httpd = fdb_ui.make_server(self.service, 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3)

    def request(self, method, path, body=None, token=True, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=15)
        request_headers = {'Host': '127.0.0.1:%d' % self.port}
        if token:
            request_headers['X-FDB-Token'] = self.httpd.token
        if body is not None:
            request_headers['Content-Type'] = 'application/json'
            body = json.dumps(body).encode('utf-8')
        request_headers.update(headers or {})
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    def test_token_host_origin_and_path_traversal(self):
        self.assertEqual(self.request('GET', '/', token=False)[0], 200)
        status, problem = self.request('GET', '/api/meta', token=False)
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(problem)['error']['message'], 'Invalid access token.')
        self.assertEqual(self.request('GET', '/api/meta')[0], 200)
        self.assertEqual(self.request('GET', '/api/meta', headers={'Host': 'evil.example'})[0], 421)
        self.assertEqual(self.request('POST', '/api/replies/classify', {'text': 'x'}, headers={'Origin': 'http://evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/static/../fuck_data_brokers.py', token=False)[0], 404)
        self.assertEqual(self.request('GET', '/static/js/app.js', token=False)[0], 200)
        status, data = self.request('GET', '/static/js/i18n.js', token=False)
        self.assertEqual(status, 200)
        self.assertIn(b'Dashboard', data)

    def test_service_errors_are_sanitised(self):
        with mock.patch.object(fdb, 'BUNDLED_LIST') as path:
            path.read_text.side_effect = OSError('private test path')
            status, data = self.request('POST', '/api/brokers/import', {'mode': 'bundled'})
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(data)['error'], {
            'code': 'bundled_list_missing', 'message': 'An internal error occurred.',
            'detail': None, 'field': None,
        })
        problem = fdb_ui_service.UiError('private message', 'example', 503, 'private detail', 'private field')
        with mock.patch.object(self.service, 'dashboard', side_effect=problem):
            status, data = self.request('GET', '/api/dashboard')
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(data)['error'], {
            'code': 'example', 'message': 'An internal error occurred.', 'detail': None, 'field': None,
        })

    def test_profile_import_generate_and_dashboard_over_http(self):
        status, data = self.request('POST', '/api/brokers/import', {'mode': 'bundled'})
        self.assertEqual(status, 200, data)
        status, data = self.request('PUT', '/api/profile', {
            'name': 'Avery Exampleton', 'email': 'avery@example.com', 'city': 'Sampleville',
            'region': 'CA', 'country': 'USA', 'place': 'california',
        })
        self.assertEqual(status, 200, data)
        status, data = self.request('POST', '/api/requests/generate', {'limit': 2})
        self.assertEqual(status, 200, data)
        self.assertEqual(json.loads(data)['written'], 2)
        status, data = self.request('GET', '/api/dashboard')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['stats']['letters_total'], 2)

    def test_inbox_context_and_backup_endpoints(self):
        status, data = self.request('GET', '/api/inbox')
        self.assertEqual(status, 200)
        self.assertIn('imap', json.loads(data))
        status, data = self.request('POST', '/api/state/backup', {})
        self.assertEqual(status, 200)
        self.assertTrue(Path(self.folder.name, 'outbox', 'backups').is_dir())
        status, data = self.request('POST', '/api/inbox', {'password': 'x'})
        self.assertEqual(status, 400, 'inbox reading requires an explicit confirmation')

    def test_read_only_mode_rejects_mutations(self):
        read_only = fdb_ui_service.UiService(offline=True, read_only=True)
        httpd = fdb_ui.make_server(read_only, 0)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            body = json.dumps({'name': 'Avery Exampleton'}).encode('utf-8')
            connection.request('PUT', '/api/profile', body=body, headers={
                'Host': '127.0.0.1:%d' % port,
                'X-FDB-Token': httpd.token,
                'Content-Type': 'application/json',
            })
            response = connection.getresponse()
            self.assertEqual(response.status, 403)
            response.read()
            connection.close()

            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            body = json.dumps({'text': 'Please send a copy of your passport.'}).encode('utf-8')
            connection.request('POST', '/api/replies/classify', body=body, headers={
                'Host': '127.0.0.1:%d' % port,
                'X-FDB-Token': httpd.token,
                'Content-Type': 'application/json',
            })
            response = connection.getresponse()
            self.assertEqual(response.status, 200, 'classification is read-only and remains available')
            response.read()
            connection.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=3)


class SmtpCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        os.environ['FDB_HOME'] = self.folder.name
        self.addCleanup(lambda: os.environ.pop('FDB_HOME', None))
        for key in ('FDB_SMTP_HOST', 'FDB_SMTP_PORT', 'FDB_SMTP_USER', 'FDB_SMTP_PASS', 'FDB_IMAP_HOST'):
            os.environ.pop(key, None)
            self.addCleanup(lambda key=key: os.environ.pop(key, None))
        self.service = fdb_ui_service.UiService(offline=False)
        self.service.save_profile({'name': 'Avery Exampleton', 'email': 'avery@gmail.com', 'city': 'Sampleville', 'region': 'CA', 'country': 'USA', 'place': 'california'})
        self.service.add_broker({'name': 'Mail Broker', 'email': 'privacy@broker.example.com'})
        self.service.generate({'limit': 1})

    def mail_server(self):
        seen = []

        class Server:
            def __init__(self, host, port, local_hostname=None, timeout=None):
                self.host = host

            def __enter__(self):
                return self

            def __exit__(self, *problem):
                return False

            def starttls(self, context=None):
                pass

            def login(self, user, password):
                self.password = password

            def send_message(self, message):
                seen.append(message)

        return seen, mock.patch.object(fdb.smtplib, 'SMTP', Server), mock.patch.object(fdb.time, 'sleep', lambda seconds: None)

    def test_password_is_never_stored_and_each_message_is_recorded(self):
        password = secrets.token_hex(12)
        seen, server, no_wait = self.mail_server()
        with server, no_wait:
            result = self.service.send_smtp({'limit': 1, 'password': password, 'confirm': True})
        self.assertTrue(result['ok'], result)
        self.assertEqual(len(seen), 1)
        self.assertEqual(result['remaining'], 0)
        self.assertNotIn(password, Path(self.folder.name, 'state.json').read_text(encoding='utf-8'))
        self.assertNotIn(password, json.dumps(result))
        self.assertEqual(fdb.load()['requests'][next(iter(fdb.load()['requests']))]['state'], 'sent')


class StartupCase(unittest.TestCase):
    def test_legacy_private_url_is_available_only_during_run(self):
        output = io.StringIO()
        server = mock.Mock(server_address=('127.0.0.1', 8765), token='synthetic-token')
        paths = []

        def check_access():
            line = next(line for line in output.getvalue().splitlines() if 'private URL in ' in line)
            path = Path(line.split('private URL in ')[1].split(' until shutdown')[0])
            paths.append(path)
            self.assertEqual(path.read_text().strip(), 'http://127.0.0.1:8765/#t=synthetic-token')
            self.assertEqual(path.stat().st_mode & 0o077, 0)

        server.serve_forever.side_effect = check_access
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {'FDB_HOME': home}), \
                mock.patch.object(fdb_ui, 'make_server', return_value=server), \
                mock.patch.object(fdb_ui.signal, 'signal'), contextlib.redirect_stdout(output):
            self.assertEqual(fdb_ui.main(['--no-browser', '--offline', '--auto-interval', '0']), 0)
        self.assertFalse(paths[0].exists())
        self.assertNotIn(server.token, output.getvalue())
        self.assertIn('offline', output.getvalue())


class StaticCase(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_authentication_and_dynamic_translations(self):
        result = subprocess.run(
            ['node', 'test_localisation.mjs'], cwd=Path(__file__).resolve().parent,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node is not installed; optional frontend translation check skipped')
    def test_modal_translations_and_french_preference(self):
        script = (
            "import fs from 'node:fs';"
            "globalThis.document={documentElement:{},body:{childNodes:[]}};"
            "globalThis.localStorage={getItem:()=>null,setItem:()=>{}};"
            "const src=fs.readFileSync('./ui/static/js/i18n.js','utf8');"
            "const i=await import('data:text/javascript;base64,'+Buffer.from(src).toString('base64'));"
            "i.initI18n();"
            "const labels=['Générer des lettres','Filtrer par nom','Lancer la routine','Modifier le suivi','Tout supprimer, compte inclus ?','Nom du courtier'];"
            "const texts=labels.map(nodeValue=>({nodeType:3,nodeValue}));"
            "i.applyLanguage({nodeType:11,childNodes:texts});"
            "process.stdout.write(texts.map(n=>n.nodeValue).join('|'));"
            "i.setLanguage('fr');process.stdout.write('|'+i.translate(labels[0]));"
        )
        result = subprocess.run(
            ['node', '--input-type=module', '-e', script],
            cwd=Path(fdb_ui.__file__).resolve().parent,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'Generate letters|Filter by name|Run routine|Edit follow-up|Delete everything, including the account?|Broker name|Générer des lettres')

    @unittest.skipUnless(shutil.which('node'), 'node is not installed; optional frontend translation check skipped')
    def test_english_default_and_saved_french(self):
        script = (
            "import fs from 'node:fs';"
            "globalThis.document={documentElement:{},body:{childNodes:[]}};"
            "let saved=null;globalThis.localStorage={getItem:()=>saved,setItem:()=>{}};"
            "const src=fs.readFileSync('./ui/static/js/i18n.js','utf8');"
            "const i=await import('data:text/javascript;base64,'+Buffer.from(src).toString('base64'));"
            "process.stdout.write(i.initI18n()+'|'+i.translate('Australie')+'|');"
            "saved='fr';process.stdout.write(i.initI18n()+'|'+i.translate('Australie')+'|');"
            "saved='en';process.stdout.write(i.initI18n());"
        )
        result = subprocess.run(
            ['node', '--input-type=module', '-e', script],
            cwd=Path(fdb_ui.__file__).resolve().parent,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'en|Australia|fr|Australie|en')

    @unittest.skipUnless(shutil.which('node'), 'node is not installed; optional frontend translation check skipped')
    def test_english_translation_catalog(self):
        script = (
            "globalThis.document={documentElement:{},body:{childNodes:[]}};"
            "globalThis.localStorage={getItem:()=>null,setItem:()=>{}};"
            "const i=await import('./ui/static/js/i18n.js');i.setLanguage('en');"
            "process.stdout.write(i.translate('Tableau de bord')+'|'+i.translate('Suppression déclarée'));"
        )
        result = subprocess.run(
            ['node', '--input-type=module', '-e', script],
            cwd=Path(fdb_ui.__file__).resolve().parent,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'Dashboard|Deletion claimed')

    @unittest.skipUnless(shutil.which('node'), 'node is not installed; optional frontend syntax check skipped')
    def test_frontend_modules_parse_as_es_modules(self):
        root = Path(fdb_ui.__file__).resolve().parent / 'ui' / 'static' / 'js'
        with tempfile.TemporaryDirectory() as folder:
            for path in sorted(root.glob('*.js')):
                target = Path(folder) / (path.stem + '.mjs')
                shutil.copyfile(path, target)
                result = subprocess.run(
                    ['node', '--check', str(target)],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, path.name + ': ' + (result.stderr or result.stdout))

    def test_frontend_uses_no_html_injection_or_external_assets(self):
        root = Path(fdb_ui.__file__).resolve().parent / 'ui'
        files = list(root.rglob('*.js')) + list(root.rglob('*.html')) + list(root.rglob('*.css'))
        self.assertTrue(files)
        for path in files:
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('.innerHTML =', text, path)
            self.assertNotIn('outerHTML', text, path)
            self.assertNotIn('document.write', text, path)
            self.assertNotIn('eval(', text, path)
            self.assertNotIn('new Function', text, path)
            self.assertNotIn('type="file"', text, path)
            self.assertNotIn('multipart/form-data', text, path)
            self.assertNotIn('src="http', text, path)
            self.assertNotIn('href="http', text, path)
            self.assertNotIn('@import url(http', text, path)

    def test_csp_is_strict(self):
        self.assertIn("default-src 'self'", fdb_ui.CSP)
        self.assertIn("script-src 'self'", fdb_ui.CSP)
        self.assertIn("frame-ancestors 'none'", fdb_ui.CSP)
        self.assertNotIn("'unsafe-inline'", fdb_ui.CSP)


if __name__ == '__main__':
    unittest.main()
