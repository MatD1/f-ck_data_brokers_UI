"""Configuration for the local Flask UI."""
import os
import re
import secrets
import tempfile
import urllib.parse
from pathlib import Path

import fuck_data_brokers as fdb

UI_ROOT = Path(__file__).resolve().parent.parent / 'ui'
READ_ONLY_POSTS = {'/api/replies/classify', '/api/requests/preview'}
DEFAULT_PORT = 8080
TOKEN_FILE_NAME = 'ui_token'
TOKEN_PATTERN = re.compile(r'^[A-Za-z0-9_-]{8,256}$')


def env_int(name, default, low=0, high=10 ** 9):
    try:
        value = int(os.environ.get(name) or default)
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


class WebConfig:
    def __init__(self, host='0.0.0.0', port=DEFAULT_PORT, public_url='', token='',
                 token_file='', offline=False, read_only=False, log_file='', auto_interval=None,
                 auto_limit=None, auto_initial_delay=None, allow_scheduler=True):
        self.host = host
        self.port = int(port)
        self.offline = bool(offline)
        self.read_only = bool(read_only)
        self.state_home = fdb.home()
        self.ui_root = UI_ROOT
        self.token_file = Path(token_file or os.environ.get('FDB_UI_TOKEN_FILE')
                               or (self.state_home / TOKEN_FILE_NAME)).expanduser()
        self.token, self.token_source = self._resolve_token(token)
        self.log_file = log_file or os.environ.get('FDB_UI_LOG') or ''
        self.timezone = os.environ.get('TZ') or 'UTC'
        self.auto_interval = (env_int('FDB_UI_AUTO_INTERVAL', 0) if auto_interval is None
                              else max(0, int(auto_interval)))
        self.auto_limit = (env_int('FDB_UI_AUTO_LIMIT', 20, 1, 100) if auto_limit is None
                           else max(1, min(100, int(auto_limit))))
        self.auto_initial_delay = (env_int('FDB_UI_AUTO_INITIAL_DELAY', 60)
                                   if auto_initial_delay is None else max(0, int(auto_initial_delay)))
        self.allow_scheduler = bool(allow_scheduler)
        self.public_url = (public_url or os.environ.get('FDB_UI_PUBLIC_URL')
                           or 'http://127.0.0.1:%d/' % self.port).rstrip('/')
        self.allowed_hosts = {
            '127.0.0.1:%d' % self.port,
            'localhost:%d' % self.port,
        }
        self.allowed_origins = {
            'http://127.0.0.1:%d' % self.port,
            'http://localhost:%d' % self.port,
        }
        public = urllib.parse.urlsplit(self.public_url)
        if public.netloc:
            self.allowed_hosts.add(public.netloc)
            self.allowed_origins.add((public.scheme or 'http') + '://' + public.netloc)
        if public.hostname:
            self.allowed_hosts.add(public.hostname)
        for extra in str(os.environ.get('FDB_UI_ALLOWED_HOSTS') or '').split(','):
            extra = extra.strip()
            if not extra:
                continue
            if ':' not in extra:
                extra = '%s:%d' % (extra, self.port)
            self.allowed_hosts.add(extra)
            self.allowed_origins.add('http://' + extra)
        self.allowed_hosts.update({'localhost', '127.0.0.1'})
        self.allowed_origins.update({'http://localhost', 'http://127.0.0.1'})

    def _resolve_token(self, given):
        """Explicit token, else the stored one, else a new token saved on disk."""
        explicit = str(given or os.environ.get('FDB_UI_TOKEN') or '').strip()
        if explicit:
            return explicit, 'option' if given else 'environment'
        stored = self._read_token()
        if stored:
            return stored, 'file'
        token = secrets.token_urlsafe(32)
        if self._write_token(token):
            return token, 'file'
        return token, 'session'

    def _read_token(self):
        try:
            stored = self.token_file.read_text(encoding='utf-8').strip()
        except (OSError, UnicodeDecodeError):
            return ''
        if not TOKEN_PATTERN.fullmatch(stored):
            return ''
        try:
            os.chmod(self.token_file, 0o600)
        except OSError:
            return ''
        return stored

    def _write_token(self, token):
        """Store the token with 0600 permissions; return False if the disk refuses."""
        temporary = None
        try:
            self.token_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(prefix='.ui-token-', dir=self.token_file.parent)
            temporary = Path(name)
            with os.fdopen(handle, 'w', encoding='utf-8') as stream:
                stream.write(token + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.token_file)
            return True
        except OSError:
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @property
    def token_persistent(self):
        return self.token_source in ('file', 'environment', 'option')

    @property
    def token_detail(self):
        if self.token_source == 'file':
            return 'file %s' % self.token_file
        if self.token_source == 'environment':
            return 'FDB_UI_TOKEN environment variable'
        if self.token_source == 'option':
            return 'provided by the launcher'
        return 'temporary (cannot write to %s)' % self.token_file

    @property
    def scheduler_enabled(self):
        return bool(self.allow_scheduler and self.auto_interval > 0 and not self.read_only)
