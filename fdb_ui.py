#!/usr/bin/env python3
"""Local-only web interface for f*ck_data_brokers.

    python fdb_ui.py

The server binds to 127.0.0.1 by default. The private URL contains a
per-process token and is kept in a temporary file while the server runs.
The UI itself sends nothing to third parties.
"""
import argparse
import ipaddress
import json
import logging
import os
import secrets
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path

import fuck_data_brokers as fdb
import fdb_ui_service as service

UI_ROOT = Path(__file__).resolve().parent
STATIC_ROOT = UI_ROOT / 'ui'
STATIC_FILES = {
    'styles.css': ('ui/static/styles.css', 'text/css; charset=utf-8'),
    'favicon.svg': ('ui/static/favicon.svg', 'image/svg+xml'),
    'js/app.js': ('ui/static/js/app.js', 'text/javascript; charset=utf-8'),
    'js/api.js': ('ui/static/js/api.js', 'text/javascript; charset=utf-8'),
    'js/i18n.js': ('ui/static/js/i18n.js', 'text/javascript; charset=utf-8'),
    'js/ui.js': ('ui/static/js/ui.js', 'text/javascript; charset=utf-8'),
    'js/views.js': ('ui/static/js/views.js', 'text/javascript; charset=utf-8'),
}
READ_ONLY_POSTS = {'/api/replies/classify', '/api/requests/preview'}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")
MAX_BODY = 1024 * 1024


def env_int(name, default, low=0, high=10 ** 9):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def setup_logging(path):
    logger = logging.getLogger('fdb_ui')
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if path:
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(target.parent, 0o700)
        except OSError:
            pass
        handler = RotatingFileHandler(str(target), maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8')
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        logger.addHandler(handler)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
    else:
        logger.addHandler(logging.NullHandler())
    return logger


class AutoScheduler(threading.Thread):
    """Run the CLI-equivalent routine from inside the web server.

    The scheduled pass refreshes the public broker list, writes the next
    letters, prepares forms and reminders, and rebuilds the CLI pages. It never
    sends an email and never reads a mailbox. A Docker deployment can therefore
    use it without an external cron daemon.
    """

    def __init__(self, ui_service, interval, limit, initial_delay, logger):
        super().__init__(name='fdb-auto-scheduler', daemon=True)
        self.service = ui_service
        self.interval = max(60, int(interval))
        self.limit = max(1, min(100, int(limit)))
        self.initial_delay = max(0, int(initial_delay))
        self.logger = logger
        self.stop_event = threading.Event()
        self.next_run = time.time() + self.initial_delay
        self.last_result = {}
        self.last_error = ''

    def run(self):
        if self.stop_event.wait(self.initial_delay):
            return
        while not self.stop_event.is_set():
            self.next_run = time.time() + self.interval
            try:
                result = self.service.routine({'limit': self.limit})
                self.last_result = {
                    'new_brokers': result.get('new_brokers', 0),
                    'letters_written': result.get('letters_written', 0),
                    'forms_waiting': result.get('forms_waiting', 0),
                    'reminders_written': result.get('reminders_written', 0),
                    'complaints_ready': result.get('complaints_ready', 0),
                    'waiting_to_send': result.get('waiting_to_send', 0),
                }
                self.last_error = ''
                self.logger.info(
                    'Scheduled routine: new_brokers=%s letters=%s forms_waiting=%s reminders=%s complaints=%s waiting=%s',
                    self.last_result['new_brokers'], self.last_result['letters_written'],
                    self.last_result['forms_waiting'], self.last_result['reminders_written'],
                    self.last_result['complaints_ready'], self.last_result['waiting_to_send'])
            except Exception as problem:
                self.last_error = (str(problem) or type(problem).__name__)[:240]
                self.logger.warning('Scheduled routine failed: %s', type(problem).__name__)
            wait = self.interval
            if any(word in self.last_error.lower() for word in ('profile', 'setup', 'who you are')):
                wait = min(self.interval, 300)
            if self.stop_event.wait(wait):
                break

    def stop(self):
        self.stop_event.set()

    def info(self):
        return {
            'enabled': True,
            'interval_seconds': self.interval,
            'limit': self.limit,
            'initial_delay_seconds': self.initial_delay,
            'next_run': int(self.next_run),
            'last_result': self.last_result,
            'last_error': self.last_error,
        }


class UiHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        error = __import__('sys').exc_info()[1]
        if isinstance(error, (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


class UiHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'fdb-ui/' + service.UI_VERSION
    sys_version = ''

    # ---------------------------------------------------------------- server plumbing

    def log_message(self, fmt, *args):
        path = str(self.path).split('?', 1)[0]
        logger = getattr(self.server, 'logger', None)
        if not logger:
            return
        has_file = any(not isinstance(handler, logging.NullHandler) for handler in logger.handlers)
        if getattr(self.server, 'verbose', False) or has_file:
            logger.info('%s %s', self.command, path)

    def _send_common_headers(self, content_type, length, extra=None):
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(length))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
        self.send_header('Content-Security-Policy', CSP)
        for key, value in (extra or {}).items():
            self.send_header(key, value)

    def _send_json(self, payload, status=200):
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self._send_common_headers('application/json; charset=utf-8', len(data))
        self.end_headers()
        if self.command == 'HEAD':
            return
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_bytes(self, data, content_type, status=200, extra=None):
        self.send_response(status)
        self._send_common_headers(content_type, len(data), extra)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_error(self, status, code, message, detail=None, field=None):
        if status >= 500:
            message, detail, field = 'An internal error occurred.', None, None
        self._send_json({'error': {'code': code, 'message': message, 'detail': detail, 'field': field}}, status)

    def _serve_file(self, relative, content_type):
        target = UI_ROOT / relative
        try:
            data = target.read_bytes()
        except OSError:
            self._send_error(404, 'not_found', 'File not found.')
            return
        self._send_bytes(data, content_type)

    def _serve_index(self):
        self._serve_file('ui/index.html', 'text/html; charset=utf-8')

    # ---------------------------------------------------------------- security

    def _check_host(self):
        host = str(self.headers.get('Host') or '').lower()
        if not host:
            raise service.UiError('Host header missing.', 'bad_host', 400)
        allowed = getattr(self.server, 'allowed_hosts', set())
        if host not in allowed:
            raise service.UiError('Host not allowed. Use 127.0.0.1 or localhost.', 'bad_host', 421)

    def _check_token(self, path):
        if path == '/api/health':
            return
        token = str(self.headers.get('X-FDB-Token') or '')
        expected = getattr(self.server, 'token', '')
        if not token.isascii() or not expected or not secrets.compare_digest(token, expected):
            raise service.UiError("Invalid access token.", 'unauthorized', 401)

    def _check_origin(self, method):
        if method == 'GET':
            return
        origin = str(self.headers.get('Origin') or '')
        if origin and origin not in getattr(self.server, 'allowed_origins', set()):
            raise service.UiError('Origin not allowed.', 'forbidden_origin', 403)

    def _read_json(self):
        length = self.headers.get('Content-Length')
        if length is None:
            raise service.UiError('Missing Content-Length header.', 'length_required', 411)
        try:
            length = int(length)
        except ValueError:
            raise service.UiError('Invalid Content-Length header.', 'bad_length', 400)
        if length < 0:
            raise service.UiError('Invalid Content-Length header.', 'bad_length', 400)
        if length > MAX_BODY:
            raise service.UiError('Request body too large.', 'payload_too_large', 413)
        if length == 0:
            return {}
        ctype = str(self.headers.get('Content-Type') or '').split(';', 1)[0].strip().lower()
        if ctype and ctype != 'application/json':
            raise service.UiError('The body must be JSON.', 'unsupported_media_type', 415)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise service.UiError('Invalid JSON.', 'invalid_json', 400)
        if not isinstance(payload, dict):
            raise service.UiError('The JSON body must be an object.', 'invalid_json', 400)
        return payload

    # ---------------------------------------------------------------- methods

    def do_GET(self):
        self._handle('GET')

    def do_HEAD(self):
        self._handle('HEAD')

    def do_POST(self):
        self._handle('POST')

    def do_PUT(self):
        self._handle('PUT')

    def do_DELETE(self):
        self._send_error(405, 'method_not_allowed', 'Method not allowed.')

    def do_OPTIONS(self):
        self._send_error(405, 'method_not_allowed', 'Method not allowed.')

    def _handle(self, method):
        try:
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            self._check_host()
            if path.startswith('/api/'):
                self._check_token(path)
                self._check_origin(method)
                if (method not in ('GET', 'HEAD') and path not in READ_ONLY_POSTS
                        and getattr(self.server, 'read_only', False)):
                    raise service.UiError("The interface is read-only.", 'read_only', 403)
            if method == 'GET':
                self._route_get(path, parsed.query)
            elif method == 'HEAD':
                self._route_head(path)
            elif method == 'POST':
                self._route_post(path, self._read_json())
            elif method == 'PUT':
                self._route_put(path, self._read_json())
            else:
                raise service.UiError('Method not allowed.', 'method_not_allowed', 405)
        except service.UiError as problem:
            self._send_error(problem.status, problem.code, problem.message, problem.detail, problem.field)
        except fdb.Oops as problem:
            raw = str(problem)
            code, status = self._oops_status(raw)
            self._send_error(status, code, service.oops_message(raw), raw)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as problem:  # keep the server alive; never show a traceback to the browser
            logger = getattr(self.server, 'logger', None)
            if logger:
                logger.error('Unhandled request error: %s', type(problem).__name__)
            self._send_error(500, 'internal_error', "An internal error occurred.")

    def _oops_status(self, message):
        if 'Tell me who you are first' in message:
            return 'profile_required', 409
        if 'No request with reference' in message:
            return 'request_not_found', 404
        if 'That letter has not been sent yet' in message:
            return 'request_not_sent', 409
        if 'not waiting on a form' in message:
            return 'not_form', 409
        if 'A broker needs a name' in message:
            return 'broker_invalid', 400
        if 'Use your full legal name' in message or 'look like an email' in message or 'Where you live must be' in message:
            return 'profile_invalid', 400
        if 'That reply is empty' in message:
            return 'reply_empty', 400
        if 'cannot tell which request' in message:
            return 'reply_unresolved', 400
        return 'oops', 400

    # ---------------------------------------------------------------- routing

    def _query(self, query):
        values = urllib.parse.parse_qs(query, keep_blank_values=True)
        return {key: item[-1] if item else '' for key, item in values.items()}

    def _route_head(self, path):
        if path in ('/', '/index.html'):
            self.send_response(200)
            self._send_common_headers('text/html; charset=utf-8', 0)
            self.end_headers()
        elif path == '/api/health':
            self._send_json({'ok': True})
        else:
            self._send_error(404, 'not_found', 'Resource not found.')

    def _route_get(self, path, query):
        if path in ('/', '/index.html'):
            self._serve_index()
            return
        if path == '/favicon.ico':
            self._send_error(404, 'not_found', 'Resource not found.')
            return
        if path.startswith('/static/'):
            name = path[len('/static/'):]
            target = STATIC_FILES.get(name)
            if not target:
                self._send_error(404, 'not_found', 'Resource not found.')
                return
            self._serve_file(target[0], target[1])
            return
        if path == '/api/health':
            self._send_json(self.server.service.health())
            return
        if path == '/api/meta':
            payload = self.server.service.meta()
            scheduler = getattr(self.server, 'scheduler', None)
            payload['scheduler'] = scheduler.info() if scheduler else {'enabled': False}
            self._send_json(payload)
            return
        if path == '/api/dashboard':
            self._send_json(self.server.service.dashboard())
            return
        if path == '/api/profile':
            self._send_json(self.server.service.profile_view())
            return
        if path == '/api/brokers':
            self._send_json(self.server.service.list_brokers(self._query(query)))
            return
        if path == '/api/platforms':
            self._send_json(self.server.service.platforms(self._query(query)))
            return
        if path == '/api/requests':
            self._send_json(self.server.service.list_requests(self._query(query)))
            return
        if path == '/api/send':
            self._send_json(self.server.service.send_view())
            return
        if path == '/api/forms':
            self._send_json(self.server.service.forms_view())
            return
        if path == '/api/replies/context':
            self._send_json(self.server.service.replies_context())
            return
        if path == '/api/learned':
            self._send_json(self.server.service.learned())
            return
        if path == '/api/inbox':
            self._send_json(self.server.service.inbox_view())
            return
        if path == '/api/state/export':
            data = self.server.service.export_state().encode('utf-8')
            self._send_bytes(data, 'application/json; charset=utf-8', 200, {
                'Content-Disposition': 'attachment; filename="fdb-state.json"',
                'Cache-Control': 'no-store',
            })
            return
        parts = [urllib.parse.unquote(part) for part in path.strip('/').split('/') if part]
        if len(parts) == 3 and parts[:2] == ['api', 'requests']:
            self._send_json(self.server.service.get_request(parts[2]))
            return
        self._send_error(404, 'not_found', 'Route not found.')

    def _route_post(self, path, payload):
        if path == '/api/replies/classify':
            self._send_json(self.server.service.classify_reply(payload))
            return
        if path == '/api/requests/preview':
            self._send_json(self.server.service.preview_generate(payload))
            return
        if path == '/api/brokers':
            self._send_json(self.server.service.add_broker(payload), 201)
            return
        if path == '/api/brokers/import':
            self._send_json(self.server.service.import_brokers(payload))
            return
        if path == '/api/brokers/skip':
            self._require_confirm(payload, 'skip_not_confirmed', "Confirm excluding the brokers.")
            self._send_json(self.server.service.skip_brokers(payload))
            return
        if path == '/api/requests/generate':
            self._send_json(self.server.service.generate(payload))
            return
        if path == '/api/requests/mark-sent':
            if payload.get('all'):
                self._require_confirm(payload, 'mark_all_not_confirmed', "Confirm marking all letters as sent.")
            self._send_json(self.server.service.mark_sent(payload))
            return
        if path == '/api/forms/generate':
            self._send_json(self.server.service.forms_generate(payload))
            return
        if path == '/api/send/authorise':
            self._require_confirm(payload, 'review_required', 'Confirm this recipient for the selected draft.')
            self._send_json(self.server.service.authorise_draft(payload))
            return
        if path == '/api/send/smtp':
            self._require_confirm(payload, 'send_not_confirmed', "Confirm sending the letters.")
            self._send_json(self.server.service.send_smtp(payload))
            return
        if path == '/api/replies':
            self._send_json(self.server.service.apply_reply(payload))
            return
        if path == '/api/inbox':
            self._require_confirm(payload, 'inbox_not_confirmed', 'Confirm reading your mailbox.')
            self._send_json(self.server.service.inbox(payload))
            return
        if path == '/api/mail/remove':
            self._require_confirm(payload, 'mail_remove_not_confirmed', 'Confirm removing this follow-up.')
            self._send_json(self.server.service.remove_mail(payload.get('ref', ''), payload.get('label', '')))
            return
        if path == '/api/state/backup':
            self._send_json(self.server.service.state_backup())
            return
        if path == '/api/teach':
            self._send_json(self.server.service.teach(payload))
            return
        if path == '/api/chase':
            self._send_json(self.server.service.chase())
            return
        if path == '/api/routine':
            self._send_json(self.server.service.routine(payload))
            return
        parts = [urllib.parse.unquote(part) for part in path.strip('/').split('/') if part]
        if len(parts) == 4 and parts[:2] == ['api', 'requests'] and parts[3] == 'noid':
            self._require_confirm(payload, 'noid_not_confirmed', "Confirm refusing to send an identity document.")
            self._send_json(self.server.service.noid(parts[2]))
            return
        self._send_error(404, 'not_found', 'Route not found.')

    def _route_put(self, path, payload):
        if path == '/api/profile':
            self._send_json(self.server.service.save_profile(payload))
            return
        parts = [urllib.parse.unquote(part) for part in path.strip('/').split('/') if part]
        if len(parts) == 4 and parts[:2] == ['api', 'requests'] and parts[3] == 'draft':
            self._send_json(self.server.service.edit_draft(parts[2], payload))
            return
        if len(parts) == 4 and parts[:2] == ['api', 'mail']:
            self._send_json(self.server.service.edit_mail(parts[2], parts[3], payload))
            return
        self._send_error(404, 'not_found', 'Route not found.')

    def _require_confirm(self, payload, code, message):
        if not payload.get('confirm'):
            raise service.UiError(message, code, 400)


def make_server(ui_service, port=8765, host='127.0.0.1', verbose=False, read_only=False):
    bind_host = str(host or '127.0.0.1')
    httpd = UiHttpServer((bind_host, int(port)), UiHandler)
    actual_port = httpd.server_address[1]
    httpd.service = ui_service
    httpd.scheduler = None
    httpd.token = secrets.token_urlsafe(32)
    httpd.verbose = bool(verbose)
    httpd.read_only = bool(read_only or getattr(ui_service, 'read_only', False))
    httpd.allowed_hosts = {
        '127.0.0.1:%d' % actual_port,
        'localhost:%d' % actual_port,
    }
    httpd.allowed_origins = {
        'http://127.0.0.1:%d' % actual_port,
        'http://localhost:%d' % actual_port,
    }
    if bind_host not in ('127.0.0.1', 'localhost', '::1'):
        httpd.allowed_hosts.add('%s:%d' % (bind_host, actual_port))
        httpd.allowed_origins.add('http://%s:%d' % (bind_host, actual_port))
    if actual_port == 80:
        httpd.allowed_hosts.update({'127.0.0.1', 'localhost', bind_host})
        httpd.allowed_origins.update({'http://127.0.0.1', 'http://localhost', 'http://' + bind_host})
    for extra in str(os.environ.get('FDB_UI_ALLOWED_HOSTS') or '').split(','):
        extra = extra.strip()
        if not extra:
            continue
        if ':' not in extra:
            extra = '%s:%d' % (extra, actual_port)
        httpd.allowed_hosts.add(extra)
        httpd.allowed_origins.add('http://' + extra)
    public = str(os.environ.get('FDB_UI_PUBLIC_URL') or '').strip()
    if public:
        parsed = urllib.parse.urlsplit(public)
        if parsed.netloc:
            httpd.allowed_hosts.add(parsed.netloc)
            httpd.allowed_origins.add((parsed.scheme or 'http') + '://' + parsed.netloc)
        if parsed.hostname:
            httpd.allowed_hosts.add(parsed.hostname)
    return httpd


def _configure_environment(args):
    if args.home:
        home = Path(args.home).expanduser().resolve()
        if home.exists() and not home.is_dir():
            raise SystemExit("--home must point to a directory: %s" % home)
        os.environ['FDB_HOME'] = str(home)
    if args.smtp_host:
        os.environ['FDB_SMTP_HOST'] = args.smtp_host
    if args.smtp_port:
        os.environ['FDB_SMTP_PORT'] = str(args.smtp_port)
    if args.smtp_user:
        os.environ['FDB_SMTP_USER'] = args.smtp_user
    if args.imap_host:
        os.environ['FDB_IMAP_HOST'] = args.imap_host


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='fdb_ui',
        description="Local interface for f*ck_data_brokers. Data stays on this computer.",
    )
    parser.add_argument('--port', type=int, default=8765, help='local port (default: 8765)')
    parser.add_argument('--host', default='127.0.0.1', help="IPv4 bind address (default: 127.0.0.1)")
    parser.add_argument('--allow-remote', action='store_true', help='allow a non-loopback bind address')
    parser.add_argument('--public-url', default='', help='public URL (default: http://HOST:PORT/)')
    parser.add_argument('--no-browser', action='store_true', help="do not open a browser")
    parser.add_argument('--offline', action='store_true', help='use the bundled list only and disable registry access, SMTP and IMAP')
    parser.add_argument('--read-only', action='store_true', help='allow read-only access')
    parser.add_argument('--home', default='', help='FDB_HOME directory (default: ~/.fuck_data_brokers)')
    parser.add_argument('--smtp-host', default='', help='SMTP server for this session (FDB_SMTP_HOST)')
    parser.add_argument('--smtp-port', type=int, default=0, help='SMTP port for this session (FDB_SMTP_PORT)')
    parser.add_argument('--smtp-user', default='', help='SMTP user for this session (FDB_SMTP_USER)')
    parser.add_argument('--imap-host', default='', help='IMAP server for this session (FDB_IMAP_HOST)')
    parser.add_argument('--verbose', action='store_true', help='log methods and paths without query strings')
    parser.add_argument('--log-file', default=os.environ.get('FDB_UI_LOG') or '', help='persistent operational log file')
    parser.add_argument('--auto-interval', type=int, default=env_int('FDB_UI_AUTO_INTERVAL', 0), help='scheduled routine interval in seconds (0 disables it)')
    parser.add_argument('--auto-limit', type=int, default=env_int('FDB_UI_AUTO_LIMIT', 20, 1, 100), help='letters per scheduled run')
    parser.add_argument('--auto-initial-delay', type=int, default=env_int('FDB_UI_AUTO_INITIAL_DELAY', 60), help='delay in seconds before the first scheduled run')
    parser.add_argument('--version', action='store_true', help='show version information')
    args = parser.parse_args(argv)
    if args.version:
        print('fdb_ui %s / fuck_data_brokers %s' % (service.UI_VERSION, fdb.VERSION))
        return 0
    if not 0 <= args.port <= 65535:
        print('Port must be between 0 and 65535.')
        return 2
    try:
        bind_ip = ipaddress.ip_address(args.host)
    except ValueError:
        print("Use a specific IPv4 bind address, such as 203.0.113.10.")
        return 2
    if bind_ip.version != 4:
        print("--host requires an IPv4 address.")
        return 2
    if bind_ip.is_unspecified and not args.allow_remote:
        print("Binding to 0.0.0.0 requires --allow-remote. Use a specific IPv4 address.")
        return 2
    if not bind_ip.is_loopback and not args.allow_remote:
        print("A non-loopback address exposes the interface to the network. Add --allow-remote if intended.")
        return 2
    if not bind_ip.is_loopback:
        print()
        print("  WARNING: The interface will be accessible on the local network over unencrypted HTTP.")
        print("  Anyone with the access URL and token can read and change your data.")
        print("  Use only a trusted network or an SSH tunnel.")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    if hasattr(os, 'umask'):
        os.umask(0o077)
    try:
        _configure_environment(args)
    except SystemExit as problem:
        print(problem)
        return 2
    logger = setup_logging(args.log_file)
    ui_service = service.UiService(offline=args.offline, read_only=args.read_only)
    try:
        httpd = make_server(ui_service, args.port, host=args.host, verbose=args.verbose, read_only=args.read_only)
    except OSError as problem:
        print("Could not open port %s: %s" % (args.port, problem))
        print('Try another port with --port or close the program using this port.')
        return 1
    httpd.logger = logger
    port = httpd.server_address[1]
    public = (args.public_url or ('http://%s:%d/' % (args.host, port))).rstrip('/')
    url = public + '/#t=' + urllib.parse.quote(httpd.token)
    print()
    print('  f*ck_data_brokers — local interface')
    print('  State     : %s' % (fdb.home() / 'state.json'))
    print('  Origin    : %s' % service.startup_origin(public))
    # The legacy server has a per-process token. A separate --print-token
    # invocation cannot recover it, including when running without a browser.
    access_dir = tempfile.TemporaryDirectory(prefix='fdb-ui-')
    access_file = Path(access_dir.name) / 'access-url'
    access_file.write_text(url + '\n', encoding='utf-8')
    print('  Access    : private URL in %s until shutdown' % access_file)
    if args.offline:
        print('  Mode      : offline (bundled list, SMTP disabled)')
    if args.read_only:
        print('  Mode      : read-only')
    print('  Stop      : Ctrl+C')
    if args.auto_interval > 0:
        print('  Routine   : every %d seconds (up to %d letters, no sending)' % (max(60, args.auto_interval), args.auto_limit))
    if args.log_file:
        print('  Logs      : %s' % Path(args.log_file).expanduser())
    print()
    logger.info('Server starting: host=%s port=%s state_home=%s offline=%s read_only=%s',
                args.host, port, fdb.home(), args.offline, args.read_only)
    scheduler = None
    if args.auto_interval > 0 and not args.read_only:
        scheduler = AutoScheduler(ui_service, args.auto_interval, args.auto_limit, args.auto_initial_delay, logger)
        scheduler.start()
        httpd.scheduler = scheduler
        logger.info('Scheduled routine enabled: interval=%ss limit=%s initial_delay=%ss',
                    scheduler.interval, scheduler.limit, scheduler.initial_delay)
    elif args.auto_interval > 0:
        logger.warning('Scheduled routine disabled because the server is read-only')
    if not args.no_browser:
        timer = threading.Timer(0.5, lambda: webbrowser.open(url))
        timer.daemon = True
        timer.start()

    def stop(signum, frame):
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    try:
        signal.signal(signal.SIGTERM, stop)
    except (ValueError, OSError):
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        if scheduler:
            scheduler.stop()
            scheduler.join(timeout=3)
        httpd.server_close()
        access_dir.cleanup()
    return 0


if __name__ == '__main__':
    sys.exit(main())
