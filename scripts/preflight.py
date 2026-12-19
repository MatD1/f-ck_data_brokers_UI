#!/usr/bin/env python3
"""Preflight checks for the local UI, Docker image and GitHub Actions pipeline.

    python scripts/preflight.py
    python scripts/preflight.py --tests
    python scripts/preflight.py --url http://127.0.0.1:18080/
    python scripts/preflight.py --json

The script does not modify the repository and does not contact a third party.
It only opens a local TCP port briefly, reads local files and optionally calls
a local /api/health endpoint.
"""
import argparse
import importlib
import json
import os
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
REQUIRED_FILES = [
    'fuck_data_brokers.py', 'fdb_ui_service.py',
    'fdb_web/app.py', 'fdb_web/api.py', 'fdb_web/config.py',
    'fdb_web/security.py', 'fdb_web/scheduler.py',
    'ui/index.html', 'ui/static/js/app.js', 'ui/static/js/i18n.js',
    'ui/static/styles.css', 'requirements.txt',
    'Dockerfile', 'docker-compose.yml', 'docker-compose.build.yml',
    'docker/entrypoint.sh', '.github/workflows/docker-publish.yml',
    'LICENSE', 'brokers.json', 'more_brokers.json', 'platforms.json', 'learned.json',
    'docs/MCP.md', 'scripts/preflight.py', 'CHANGELOG.md',
    '.github/dependabot.yml',
]


class Results:
    def __init__(self):
        self.items = []

    def add(self, status, name, detail=''):
        self.items.append({'status': status, 'name': name, 'detail': detail})

    def ok(self, name, detail=''):
        self.add('PASS', name, detail)

    def warn(self, name, detail=''):
        self.add('WARN', name, detail)

    def fail(self, name, detail=''):
        self.add('FAIL', name, detail)

    def has_fail(self):
        return any(item['status'] == 'FAIL' for item in self.items)

    def counts(self):
        return {status: sum(1 for item in self.items if item['status'] == status)
                for status in ('PASS', 'WARN', 'FAIL')}


def file_text(name):
    return (ROOT / name).read_text(encoding='utf-8', errors='replace')


def check_files(results):
    missing = [name for name in REQUIRED_FILES if not (ROOT / name).is_file()]
    if missing:
        results.fail('Required files', 'missing: ' + ', '.join(missing))
    else:
        results.ok('Required files', str(len(REQUIRED_FILES)) + ' files present')


def check_python(results):
    version = sys.version_info
    if version < (3, 9):
        results.fail('Python', 'Python %s.%s is too old. Use Python 3.12.' % version[:2])
    elif version[:2] != (3, 12):
        results.warn('Python', 'Python %s.%s detected. The image targets 3.12.' % version[:2])
    else:
        results.ok('Python', '3.12')


def check_requirements(results):
    expected = {'Flask': 'flask', 'waitress': 'waitress', 'APScheduler': 'apscheduler'}
    missing = []
    for label, module in expected.items():
        try:
            imported = importlib.import_module(module)
            try:
                from importlib.metadata import version
                current = version(label)
            except Exception:
                current = getattr(imported, '__version__', 'installed')
            results.ok('Dependency ' + label, current)
        except Exception as problem:
            missing.append(label + ' (' + str(problem) + ')')
    if missing:
        results.fail('Python dependencies', 'install requirements.txt: ' + ', '.join(missing))
    text = file_text('requirements.txt')
    absent = [name for name in ('Flask', 'waitress', 'APScheduler') if name not in text]
    if absent:
        results.fail('requirements.txt', 'missing entries: ' + ', '.join(absent))


def check_core(results):
    try:
        import fuck_data_brokers as fdb
        import fdb_ui_service as service
    except Exception as problem:
        results.fail('Core import', str(problem))
        return
    results.ok('Core import', 'fuck_data_brokers ' + fdb.VERSION)
    if 'switzerland' not in fdb.PLACES or fdb.PLACES['switzerland'][1] != 'nldp':
        results.fail('nLPD', 'Swiss jurisdiction (nldp) missing from PLACES')
    elif 'nldp' not in fdb.LAW_TEXT or 'nldp' not in fdb.DEADLINE_DAYS or 'nldp' not in fdb.REGULATOR:
        results.fail('nLPD', 'incomplete LAW_TEXT/DEADLINE_DAYS/REGULATOR constants')
    else:
        results.ok('nLPD', 'Swiss jurisdiction and text present')
    if not hasattr(fdb, 'state_lock'):
        results.fail('State lock', 'missing state_lock, UI and MCP writes may conflict')
    else:
        results.ok('State lock', 'UI and MCP share a file lock')
    if not hasattr(fdb, 'mail_settings'):
        results.fail('Mail settings', 'missing mail_settings, cannot configure SMTP/IMAP from the UI')
    else:
        results.ok('Mail settings', 'SMTP/IMAP settings read from mail.json')
    if not hasattr(service, 'UiService'):
        results.fail('UI service', 'UiService not found')


def check_licence(results):
    path = ROOT / 'LICENSE'
    text = path.read_text(encoding='utf-8', errors='replace')
    if 'MIT License' not in text or len(text) < 500:
        results.fail('LICENSE', 'MIT license missing or truncated')
    else:
        import hashlib
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        results.ok('LICENSE', 'MIT, sha256=' + digest[:16] + '…')


def check_json(results):
    try:
        brokers = json.loads(file_text('brokers.json'))
        if not isinstance(brokers.get('brokers'), dict) or not brokers.get('brokers'):
            results.fail('brokers.json', 'invalid brokers structure')
        else:
            results.ok('brokers.json', '%s entries, %s sources' % (len(brokers['brokers']), len(brokers.get('sources', {}))))
        more = json.loads(file_text('more_brokers.json'))
        if not isinstance(more.get('brokers'), list):
            results.fail('more_brokers.json', 'missing brokers list')
        else:
            results.ok('more_brokers.json', '%s entries' % len(more['brokers']))
        platforms = json.loads(file_text('platforms.json'))
        if not isinstance(platforms.get('platforms'), list):
            results.fail('platforms.json', 'missing platforms list')
        else:
            results.ok('platforms.json', '%s entries' % len(platforms['platforms']))
        learned = json.loads(file_text('learned.json'))
        if not isinstance(learned, list):
            results.fail('learned.json', 'expected a list at the root')
        else:
            results.ok('learned.json', '%s rules' % len(learned))
    except Exception as problem:
        results.fail('JSON files', str(problem))


def check_state(results, home):
    state_file = Path(home) / 'state.json'
    if not state_file.exists():
        results.warn('state.json', 'missing, setup will run on first launch (%s)' % state_file)
        return
    try:
        state = json.loads(state_file.read_text(encoding='utf-8'))
        for key in ('brokers', 'requests'):
            if not isinstance(state.get(key), dict):
                results.fail('state.json', 'invalid key %s' % key)
                return
        profile = state.get('profile')
        if profile is not None:
            allowed = {'name', 'email', 'email2', 'city', 'region', 'country', 'place'}
            extra = set(profile) - allowed
            if extra:
                results.fail('state.json', 'unexpected profile fields: ' + ', '.join(sorted(extra)))
                return
            if profile.get('place') not in ('california', 'us_other', 'quebec', 'canada_other', 'eu', 'uk', 'brazil', 'switzerland', 'australia', 'other'):
                results.fail('state.json', 'unknown jurisdiction: ' + str(profile.get('place')))
                return
        results.ok('state.json', '%s brokers, %s requests' % (len(state.get('brokers', {})), len(state.get('requests', {}))))
    except Exception as problem:
        results.fail('state.json', str(problem))


def check_data_dir(results, home):
    path = Path(home)
    try:
        path.mkdir(parents=True, exist_ok=True)
        if not os.access(path, os.W_OK):
            results.fail('Data directory', 'not writable: %s' % path)
        else:
            results.ok('Data directory', str(path))
    except Exception as problem:
        results.fail('Data directory', str(problem))


def check_port(results, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(('127.0.0.1', port))
        results.ok('Local port', '127.0.0.1:%s available' % port)
    except OSError as problem:
        results.warn('Local port', '127.0.0.1:%s unavailable (%s). Set FDB_UI_PORT or free the port.' % (port, problem))
    finally:
        sock.close()


def check_docker(results, skip):
    if skip:
        results.warn('Docker', 'Docker checks skipped (--skip-docker)')
        return
    docker = shutil_which('docker')
    if not docker:
        results.warn('Docker', 'Docker executable missing, checks skipped')
        return
    results.ok('Docker', docker)
    dockerfile = file_text('Dockerfile')
    for token in ('FROM python:3.12-slim', 'USER app', 'HEALTHCHECK', 'EXPOSE 8080'):
        if token not in dockerfile:
            results.fail('Dockerfile', 'missing pattern: ' + token)
    if not all(token in dockerfile for token in ('FROM python:3.12-slim', 'USER app', 'HEALTHCHECK', 'EXPOSE 8080')):
        return
    results.ok('Dockerfile', 'base 3.12, non-root, healthcheck 8080')
    compose = file_text('docker-compose.yml')
    expected = ('ghcr.io/lolo1580/f-ck_data_brokers_ui', '/app/data', 'FDB_SMTP_PASS', 'TZ', 'fdb-mcp')
    for token in expected:
        if token not in compose:
            results.fail('docker-compose.yml', 'missing pattern: ' + token)
    if all(token in compose for token in expected):
        results.ok('docker-compose.yml', 'GHCR image, /app/data volume, SMTP/TZ, MCP service')
    try:
        result = subprocess.run(['docker', 'compose', '--profile', 'mcp', 'config', '--quiet'],
                                cwd=ROOT, capture_output=True, text=True, timeout=30)
        if result.returncode:
            results.fail('docker compose config', (result.stderr or result.stdout).strip()[:240])
        else:
            results.ok('docker compose config', 'valid, including the mcp profile')
    except Exception as problem:
        results.fail('docker compose config', str(problem))


def shutil_which(name):
    from shutil import which
    return which(name)


def check_workflow(results):
    path = ROOT / '.github/workflows/docker-publish.yml'
    text = path.read_text(encoding='utf-8', errors='replace')
    expected = ['contents: read', 'persist-credentials: false', 'pull_request:',
                'pip_audit --strict', 'python" -m unittest -v', 'workflow_dispatch:']
    missing = [token for token in expected if token not in text]
    unsafe = [token for token in ('packages: write', 'id-token: write',
                                   'docker/build-push-action', 'pull_request_target:') if token in text]
    if missing or unsafe:
        results.fail('CI workflow', 'Missing controls: ' + ', '.join(missing) + '; unsafe controls: ' + ', '.join(unsafe))
    else:
        results.ok('CI workflow', 'read-only, regression tests, dependency audit, no publishing')


def check_tests(results):
    try:
        result = subprocess.run([sys.executable, '-m', 'unittest', '-q'], cwd=ROOT,
                                capture_output=True, text=True, timeout=300)
        if result.returncode:
            details = (result.stderr or result.stdout).strip().splitlines()
            results.fail('Tests', (details[-1] if details else 'failure')[:240])
        else:
            tail = (result.stderr or result.stdout).strip().splitlines()
            results.ok('Tests', tail[-1] if tail else 'OK')
    except Exception as problem:
        results.fail('Tests', str(problem))


def check_live_url(results, url):
    try:
        with urllib.request.urlopen(url.rstrip('/') + '/api/health', timeout=5) as response:
            data = json.loads(response.read().decode('utf-8'))
        if data.get('ok'):
            results.ok('Local instance', url)
        else:
            results.warn('Local instance', 'response missing ok=true')
    except Exception as problem:
        results.fail('Local instance', str(problem))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Local preflight checks for the f*ck_data_brokers UI.')
    parser.add_argument('--home', default=os.environ.get('FDB_HOME') or str(Path.home() / '.fuck_data_brokers'))
    parser.add_argument('--port', type=int, default=int(os.environ.get('FDB_UI_PORT') or 8080))
    parser.add_argument('--tests', action='store_true', help='run python -m unittest')
    parser.add_argument('--url', default='', help='check /api/health on a local instance')
    parser.add_argument('--skip-docker', action='store_true')
    parser.add_argument('--strict', action='store_true', help='treat warnings as failures')
    parser.add_argument('--json', action='store_true', help='output JSON')
    args = parser.parse_args(argv)

    os.environ['FDB_HOME'] = args.home
    results = Results()
    check_python(results)
    check_files(results)
    check_requirements(results)
    check_core(results)
    check_licence(results)
    check_json(results)
    check_state(results, args.home)
    check_data_dir(results, args.home)
    check_port(results, args.port)
    check_docker(results, args.skip_docker)
    check_workflow(results)
    if args.tests:
        check_tests(results)
    if args.url:
        check_live_url(results, args.url)

    ok = not results.has_fail()
    if args.strict and any(item['status'] == 'WARN' for item in results.items):
        ok = False
    counts = results.counts()
    if args.json:
        print(json.dumps({'ok': ok, 'counts': counts, 'results': results.items}, indent=2, ensure_ascii=False))
    else:
        for item in results.items:
            print('%-4s %-28s %s' % (item['status'], item['name'], item['detail']))
        print()
        print('Preflight: %d PASS, %d WARN, %d FAIL' % (counts['PASS'], counts['WARN'], counts['FAIL']))
        print('Result: ' + ('OK' if ok else 'NEEDS ATTENTION'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
