"""Tests for the Flask UI transport.

Run with: python -m unittest -v test_fdb_web
Requires Flask/Waitress/APScheduler from requirements.txt.
"""
import json
import os
import tempfile
import time
import unittest
import logging
import contextlib
import io
import stat
import threading
from pathlib import Path
from unittest import mock

import fuck_data_brokers as fdb
from fdb_web.app import create_app
from fdb_web.config import WebConfig
from fdb_web.scheduler import RoutineScheduler


class FlaskCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        os.environ['FDB_HOME'] = self.folder.name
        self.addCleanup(lambda: os.environ.pop('FDB_HOME', None))
        os.environ['FDB_UI_AUTO_INTERVAL'] = '0'
        self.addCleanup(lambda: os.environ.pop('FDB_UI_AUTO_INTERVAL', None))
        for key in ('FDB_SMTP_HOST', 'FDB_SMTP_PORT', 'FDB_SMTP_USER', 'FDB_SMTP_PASS', 'FDB_IMAP_HOST'):
            os.environ.pop(key, None)
            self.addCleanup(lambda key=key: os.environ.pop(key, None))
        self.config = WebConfig(
            host='127.0.0.1', port=8080, public_url='http://127.0.0.1:8080/',
            token='test-token', allow_scheduler=False,
        )
        self.app = create_app(self.config)
        self.app.testing = True
        self.client = self.app.test_client()
        self.base = 'http://127.0.0.1:8080'

    def request(self, method, path, body=None, token=True, headers=None):
        h = {'X-FDB-Token': self.config.token} if token else {}
        h.update(headers or {})
        kwargs = {'headers': h, 'base_url': self.base}
        if body is not None:
            kwargs['json'] = body
        response = self.client.open(path, method=method, **kwargs)
        data = response.get_data()
        status = response.status_code
        response.close()
        return status, data

    def test_health_index_token_and_headers(self):
        status, data = self.request('GET', '/api/health', token=False)
        self.assertEqual(status, 200)
        self.assertIn(b'"ok":true', data)
        status, data = self.request('GET', '/', token=False)
        self.assertEqual(status, 200)
        self.assertIn(b'/static/js/app.js', data)
        self.assertEqual(self.request('GET', '/api/meta', token=False)[0], 401)
        self.assertEqual(self.request('GET', '/api/meta')[0], 200)
        status, data = self.request('GET', '/api/meta')
        self.assertIn(b'"scheduler"', data)
        self.assertEqual(self.request('GET', '/static/js/i18n.js', token=False)[0], 200)

    def test_english_boot_and_api_errors(self):
        _, page = self.request('GET', '/', token=False)
        self.assertIn(b'<html lang="en">', page)
        self.assertIn('Loading…'.encode(), page)
        self.assertIn(b'aria-label="Main navigation"', page)
        cases = [
            ('GET', '/api/meta', None, False, 401, 'unauthorized', 'Invalid access token.'),
            ('POST', '/api/send/smtp', {}, True, 400, 'send_not_confirmed', 'Confirm sending the letters.'),
            ('POST', '/api/replies/classify', {}, True, 400, 'reply_empty', 'Paste the broker reply first.'),
            ('PUT', '/api/settings/mail', {'smtp_port': 'bad'}, True, 400, 'mail_invalid',
             'The port must be a number between 1 and 65535.'),
            ('GET', '/api/requests/req-example', None, True, 404, 'request_not_found',
             'No request with reference req-example.'),
        ]
        for method, path, body, token, status, code, message in cases:
            with self.subTest(path=path):
                actual, data = self.request(method, path, body, token)
                error = json.loads(data)['error']
                self.assertEqual((actual, error['code'], error['message']), (status, code, message))
                if code == 'mail_invalid':
                    self.assertEqual(error['field'], 'smtp_port')

    def test_non_ascii_token_is_rejected_without_a_crash(self):
        config = WebConfig(host='127.0.0.1', port=8080, public_url='http://127.0.0.1:8080/',
                           token='cl\u00e9', allow_scheduler=False)
        client = create_app(config).test_client()
        response = client.get('/api/meta', headers={'X-FDB-Token': 'cl\u00e9'}, base_url=self.base)
        self.assertEqual(response.status_code, 401)
        response.close()

    def test_confirmation_requires_json_boolean(self):
        for value in ('false', 'true', 1, [], {}):
            self.assertEqual(self.request('POST', '/api/send/smtp', {'confirm': value})[0], 400)
            self.assertEqual(self.request('POST', '/api/send/authorise', {'confirm': value})[0], 400)
        self.assertEqual(self.request('POST', '/api/inbox', {'confirm': 'false'})[0], 400)

    def test_smtp_review_requires_authenticated_recipient_confirmation(self):
        state = fdb.load()
        fdb.set_profile(state, 'Avery Exampleton', 'avery@example.com', '', '', '', 'other')
        key = fdb.add_broker(state, 'Example', 'privacy@example.com')
        draft = fdb.prepare(state)[0]
        state['profile']['place'] = 'australia'
        fdb.save(state)
        data = dict(ref=draft['ref'], broker_key=key, to='privacy@example.com', confirm=True)
        endpoint = '/api/send/authorise'
        self.assertEqual(self.request('POST', endpoint, data, token=False)[0], 401)
        with mock.patch.dict(os.environ, FDB_SMTP_HOST='smtp.example.com'), mock.patch.object(fdb, 'smtp_send') as sender:
            status, response = self.request('POST', '/api/send/smtp', {'confirm': True, 'password': 'test'})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(response)['held'][0]['ref'], draft['ref'])
            self.assertEqual(self.request('POST', endpoint, data)[0], 200)
            self.assertTrue(json.loads(self.request('GET', '/api/send')[1])['items'][0]['sendable'])
            sender.assert_not_called()

    def test_mail_write_failure_is_sanitised(self):
        with mock.patch('fdb_ui_service.os.replace', side_effect=OSError('private test path')):
            status, data = self.request('PUT', '/api/settings/mail', {'smtp_host': 'smtp.example.com'})
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(data)['error'], {
            'code': 'mail_write_failed', 'message': 'An internal error occurred.',
            'detail': None, 'field': None,
        })

    def test_internal_errors_do_not_disclose_exception_details(self):
        service = self.app.extensions['fdb_service']
        marker = 'private exception marker'
        with mock.patch.object(service, 'dashboard', side_effect=RuntimeError(marker)):
            status, data = self.request('GET', '/api/dashboard')
        self.assertEqual(status, 500)
        self.assertNotIn(marker.encode(), data)
        self.assertIsNone(json.loads(data)['error']['detail'])

    def test_host_and_origin_are_checked(self):
        self.assertEqual(self.request('GET', '/api/meta', headers={'Host': 'evil.example'})[0], 421)
        self.assertEqual(self.request('POST', '/api/replies/classify', {'text': 'x'}, headers={'Origin': 'http://evil.example'})[0], 403)

    def test_mail_settings_are_saved_from_the_ui(self):
        status, data = self.request('GET', '/api/settings/mail')
        self.assertEqual(status, 200, data)
        view = json.loads(data)
        self.assertEqual(view['sources']['smtp_host'], 'none')
        status, data = self.request('PUT', '/api/settings/mail', {
            'smtp_host': 'smtp.example.org', 'smtp_port': '2525',
            'smtp_user': 'me@example.org', 'imap_host': 'imap.example.org',
        })
        self.assertEqual(status, 200, data)
        saved = Path(self.folder.name) / 'mail.json'
        payload = json.loads(saved.read_text(encoding='utf-8'))
        self.assertEqual(payload['smtp_host'], 'smtp.example.org')
        self.assertEqual(payload['smtp_port'], 2525)
        self.assertNotIn('password', json.dumps(payload).lower())
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode), 0o600)
        self.assertEqual(fdb.smtp_host({'email': 'x@example.org'}), 'smtp.example.org')
        self.assertEqual(fdb.smtp_port(), 2525)
        self.assertEqual(fdb.imap_host({'email': 'x@example.org'}), 'imap.example.org')
        status, data = self.request('GET', '/api/inbox')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['imap']['user'], 'me@example.org')
        self.assertEqual(self.request('PUT', '/api/settings/mail', {'smtp_host': 'bad host'})[0], 400)
        self.assertEqual(self.request('PUT', '/api/settings/mail', {'smtp_port': '70000'})[0], 400)
        partial = self.request('PUT', '/api/settings/mail', {'smtp_port': '587'})
        self.assertEqual(partial[0], 200)
        merged = json.loads(saved.read_text(encoding='utf-8'))
        self.assertEqual(merged['smtp_host'], 'smtp.example.org')
        self.assertEqual(merged['smtp_port'], 587)
        status, data = self.request('PUT', '/api/settings/mail', {'reset': True})
        self.assertEqual(status, 200, data)
        self.assertFalse(saved.exists())
        self.assertEqual(json.loads(data)['sources']['smtp_host'], 'none')

    def test_corrupt_mail_json_is_ignored(self):
        (Path(self.folder.name) / 'mail.json').write_text('{not json', encoding='utf-8')
        status, data = self.request('GET', '/api/settings/mail')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['sources']['smtp_host'], 'none')
        status, data = self.request('PUT', '/api/settings/mail', {'smtp_host': 'smtp.example.net'})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['effective']['smtp_host'], 'smtp.example.net')

    def test_mail_settings_file_wins_over_the_environment(self):
        os.environ['FDB_SMTP_HOST'] = 'smtp.env.example'
        self.addCleanup(lambda: os.environ.pop('FDB_SMTP_HOST', None))
        status, data = self.request('GET', '/api/settings/mail')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['sources']['smtp_host'], 'environment')
        status, data = self.request('PUT', '/api/settings/mail', {'smtp_host': 'smtp.file.example'})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['effective']['smtp_host'], 'smtp.file.example')
        self.assertEqual(json.loads(data)['sources']['smtp_host'], 'file')

    def test_profile_import_generate_and_nldp(self):
        status, _ = self.request('POST', '/api/brokers/import', {'mode': 'bundled'})
        self.assertEqual(status, 200)
        status, data = self.request('PUT', '/api/profile', {
            'name': 'Avery Exampleton', 'email': 'avery@example.com',
            'city': 'Geneva', 'region': 'GE', 'country': 'Switzerland',
            'place': 'switzerland',
        })
        self.assertEqual(status, 200, data)
        self.assertEqual(json.loads(data)['profile']['law'], 'nldp')
        status, data = self.request('POST', '/api/requests/generate', {'limit': 1, 'match': '01Advertising'})
        self.assertEqual(status, 200, data)
        ref = json.loads(data)['letters'][0]['ref']
        status, data = self.request('GET', '/api/requests/' + ref)
        self.assertEqual(status, 200)
        request = json.loads(data)
        self.assertEqual(request['law'], 'nldp')
        self.assertIn('FADP/nLPD', request['body'])
        self.assertIn('FDPIC', request['regulator']['label'])
        self.assertEqual(self.request('GET', '/api/dashboard')[0], 200)
        self.assertEqual(self.request('GET', '/api/inbox')[0], 200)
        self.assertEqual(self.request('POST', '/api/state/backup', {})[0], 200)

    def test_read_only_allows_classification_and_rejects_mutations(self):
        cfg = WebConfig(host='127.0.0.1', port=8080, public_url='http://127.0.0.1:8080/',
                        token='read-token', read_only=True, allow_scheduler=False)
        app = create_app(cfg)
        app.testing = True
        client = app.test_client()
        base = 'http://127.0.0.1:8080'
        headers = {'X-FDB-Token': cfg.token}
        self.assertEqual(client.post('/api/replies/classify', base_url=base, headers=headers, json={'text': 'hello'}).status_code, 200)
        self.assertEqual(client.put('/api/profile', base_url=base, headers=headers, json={}).status_code, 403)

    def test_cli_state_is_read_by_flask(self):
        state = fdb.load()
        fdb.set_profile(state, 'Avery Exampleton', 'avery@example.com', 'Sampleville', 'CA', 'USA', 'california')
        fdb.add_broker(state, 'CLI Broker', 'privacy@cli.example.com')
        made = fdb.prepare(state, 1)
        fdb.save(state)
        status, data = self.request('GET', '/api/requests/' + made[0]['ref'])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['state'], 'draft')


class SchedulerCase(unittest.TestCase):
    def test_scheduler_log_omits_exception_contents(self):
        service = mock.Mock()
        service.routine.side_effect = RuntimeError('synthetic private detail')
        logger = logging.getLogger('test_scheduler_failure')
        scheduler = RoutineScheduler(service, 60, 7, 0, logger)
        with self.assertLogs(logger, level='WARNING') as captured:
            scheduler._run()
        self.assertIn('Scheduled routine failed: RuntimeError', captured.output[0])
        self.assertNotIn('synthetic private detail', captured.output[0])

    def test_internal_scheduler_runs_the_routine_without_sending(self):
        class FakeService:
            def __init__(self):
                self.calls = []

            def routine(self, data):
                self.calls.append(data)
                return {'new_brokers': 1, 'letters_written': 2, 'forms_waiting': 0,
                        'reminders_written': 0, 'complaints_ready': 0, 'waiting_to_send': 2}

        service = FakeService()
        logger = logging.getLogger('fdb_web_test_scheduler')
        logger.addHandler(logging.NullHandler())
        scheduler = RoutineScheduler(service, 60, 7, 0, logger, timezone='UTC')
        scheduler.start()
        deadline = time.time() + 2
        while not service.calls and time.time() < deadline:
            time.sleep(0.02)
        scheduler.stop()
        self.assertEqual(service.calls, [{'limit': 7}])
        self.assertEqual(scheduler.last_result['letters_written'], 2)
        self.assertEqual(scheduler.info()['interval_seconds'], 60)


class TokenPersistenceCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.home = Path(self.folder.name)
        self.previous = {key: os.environ.get(key) for key in
                         ('FDB_HOME', 'FDB_UI_TOKEN', 'FDB_UI_TOKEN_FILE', 'FDB_UI_PORT', 'FDB_UI_PUBLIC_URL')}
        for key in self.previous:
            os.environ.pop(key, None)
        os.environ['FDB_HOME'] = str(self.home)
        self.addCleanup(self.restore)

    def restore(self):
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_token_is_created_once_and_reused(self):
        first = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        path = self.home / 'ui_token'
        self.assertEqual(first.token_source, 'file')
        self.assertTrue(path.is_file())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        second = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        self.assertEqual(second.token, first.token)
        self.assertEqual(second.token_source, 'file')

    def test_existing_token_permissions_are_restricted(self):
        first = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        path = self.home / 'ui_token'
        path.chmod(0o644)
        second = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        self.assertEqual(first.token, second.token)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_environment_token_wins_and_is_not_written(self):
        os.environ['FDB_UI_TOKEN'] = 'fixed-token-for-tests'
        config = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        self.assertEqual(config.token, 'fixed-token-for-tests')
        self.assertEqual(config.token_source, 'environment')
        self.assertFalse((self.home / 'ui_token').exists())

    def test_undecodable_token_file_is_replaced(self):
        path = self.home / 'ui_token'
        path.write_bytes(b'\xff\xfe\x00broken')
        config = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        self.assertEqual(config.token_source, 'file')
        self.assertTrue(path.read_text(encoding='utf-8').strip())

    def test_invalid_token_file_is_replaced(self):
        path = self.home / 'ui_token'
        path.write_text('not a token!\n', encoding='utf-8')
        config = WebConfig(host='127.0.0.1', port=8080, allow_scheduler=False)
        self.assertNotEqual(config.token, 'not a token!')
        self.assertEqual(config.token_source, 'file')
        self.assertEqual(path.read_text(encoding='utf-8').strip(), config.token)

    def test_startup_output_keeps_the_access_url_private(self):
        from fdb_web.__main__ import main

        output = io.StringIO()
        os.environ['FDB_UI_TOKEN'] = 'synthetic-web-token'
        public = 'http://example:synthetic-marker@example.com:8080/private-path?example=123#t=synthetic-web-token'
        with mock.patch('fdb_web.__main__.serve'), contextlib.redirect_stdout(output):
            self.assertEqual(main(['--offline', '--read-only', '--no-scheduler', '--public-url', public]), 0)
        text = output.getvalue()
        self.assertIn('python -m fdb_web --print-token', text)
        self.assertIn('offline', text)
        self.assertIn('read-only', text)
        self.assertIn('http://example.com:8080/', text)
        self.assertNotIn('synthetic-marker', text)
        self.assertNotIn('private-path', text)
        self.assertNotIn('example=123', text)
        self.assertNotIn('#t=', text)
        self.assertNotIn(os.environ['FDB_UI_TOKEN'], text)

    def test_print_token_url_precedence(self):
        from fdb_web.__main__ import main

        os.environ['FDB_UI_TOKEN'] = 'synthetic-token'
        for published, public, flags, expected in [
            ('', '', [], 'http://127.0.0.1:8080'),
            ('', '', ['--port', '8765'], 'http://127.0.0.1:8765'),
            ('18080', '', [], 'http://127.0.0.1:18080'),
            ('18080', '', ['--port', '8080'], 'http://127.0.0.1:8080'),
            ('18080', 'https://ui.example.com/', [], 'https://ui.example.com'),
            ('18080', 'https://ui.example.com/', ['--public-url', 'https://other.example.com/ui/'],
             'https://other.example.com/ui'),
        ]:
            with self.subTest(published=published, public=public, flags=flags):
                os.environ['FDB_UI_PORT'] = published
                os.environ['FDB_UI_PUBLIC_URL'] = public
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(main(['--print-token', *flags]), 0)
                self.assertEqual(output.getvalue().strip(), expected + '/#t=synthetic-token')

    def test_published_port_does_not_change_server_binding(self):
        from fdb_web.__main__ import main

        os.environ['FDB_UI_PORT'] = '18080'
        with mock.patch('fdb_web.__main__.serve') as serve, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['--offline', '--no-scheduler']), 0)
        self.assertEqual(serve.call_args.kwargs['port'], 8080)

    def test_print_token_is_stable_across_calls(self):
        from fdb_web.__main__ import main

        def printed():
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(['--print-token', '--home', str(self.home),
                             '--public-url', 'http://127.0.0.1:8080/'])
            return code, output.getvalue().strip()

        first_code, first = printed()
        second_code, second = printed()
        self.assertEqual((first_code, second_code), (0, 0))
        self.assertTrue(first.startswith('http://127.0.0.1:8080/#t='))
        self.assertEqual(first, second)


class StateLockCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        previous = os.environ.get('FDB_HOME')
        os.environ['FDB_HOME'] = self.folder.name

        def restore():
            if previous is None:
                os.environ.pop('FDB_HOME', None)
            else:
                os.environ['FDB_HOME'] = previous

        self.addCleanup(restore)

    def test_lock_is_reentrant(self):
        with fdb.state_lock():
            with fdb.state_lock():
                self.assertTrue(Path(self.folder.name, 'outbox', '.state.lock').exists())

    def test_lock_serialises_threads(self):
        order = []

        def worker():
            with fdb.state_lock():
                order.append('worker')

        with fdb.state_lock():
            thread = threading.Thread(target=worker)
            thread.start()
            time.sleep(0.2)
            self.assertEqual(order, [])
        thread.join(2)
        self.assertEqual(order, ['worker'])


if __name__ == '__main__':
    unittest.main()
