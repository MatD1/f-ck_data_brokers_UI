"""Local service layer for the f*ck_data_brokers web UI.

The CLI module is the single source of truth.  This module only:
  * loads and saves the same state.json through fdb.load()/fdb.save();
  * projects that state into JSON-friendly views for the browser;
  * calls the CLI's existing actions.

No network request is made by this module except when the caller explicitly
asks for a live registry import or an SMTP send.
"""
import contextlib
import json
import os
import re
import smtplib
import stat
import threading
import time
import unicodedata
import urllib.parse
from pathlib import Path

import fuck_data_brokers as fdb

UI_VERSION = '0.1.1'

PLACE_LABELS = {
    'california': 'Californie',
    'us_other': 'Autre État américain',
    'quebec': 'Québec',
    'canada_other': 'Canada hors Québec',
    'eu': 'Union européenne',
    'uk': 'Royaume-Uni',
    'brazil': 'Brésil',
    'switzerland': 'Suisse',
    'australia': 'Australie',
    'other': 'Ailleurs',
}

LAW_LABELS = {
    'ccpa': 'CCPA (Californie)',
    'us_other': "Loi de l'État américain",
    'pipeda': 'PIPEDA (Canada)',
    'quebec': 'Loi 25 (Québec)',
    'gdpr': 'RGPD (UE)',
    'uk_gdpr': 'UK GDPR',
    'lgpd': 'LGPD (Brésil)',
    'nldp': 'nLPD (Suisse)',
    'au_privacy': 'Privacy Act 1988 (Australie)',
    'policy': 'Politique de confidentialité',
}

STATE_LABELS = {
    'draft': 'Lettre prête, non envoyée',
    'form': 'Formulaire à remplir',
    'sent': 'Envoyée, en attente',
    'acknowledged': 'Accusé de réception',
    'answered': 'Réponse préparée',
    'refused': 'Refusé — mise en demeure',
    'bounced': 'Adresse invalide',
    'done': 'Suppression déclarée',
    'no_record': 'Aucune donnée détenue',
    'id_wall': "Pièce d'identité refusée",
}

STATE_TONES = {
    'draft': 'neutral',
    'form': 'warning',
    'sent': 'info',
    'acknowledged': 'info',
    'answered': 'warning',
    'refused': 'danger',
    'bounced': 'warning',
    'done': 'success',
    'no_record': 'success',
    'id_wall': 'danger',
}

KIND_LABELS = {
    'done': 'Suppression déclarée',
    'no_record': 'Aucune donnée',
    'click_link': 'Lien à vérifier',
    'wants_id': "Pièce d'identité demandée",
    'use_form': 'Formulaire exigé',
    'wants_details': 'Détails supplémentaires',
    'refused': 'Refus',
    'received': 'Accusé de réception',
    'bounced': 'Adresse invalide',
    'moved': 'Nouvelle adresse',
    'unclear': 'Réponse illisible',
    'stranger': 'Expéditeur inconnu',
}

KIND_MEANINGS = {
    'done': "Ils déclarent que c'est fait. C'est une déclaration, pas une preuve.",
    'no_record': "Ils déclarent ne détenir aucune donnée. Une demande de moins.",
    'click_link': "Ils demandent de cliquer sur un lien. L'outil ne clique jamais. Vérifiez le domaine : même site du courtier, à la rigueur ; ailleurs, ignorez.",
    'wants_id': "Ils demandent une pièce d'identité. Une entreprise qui vend des données personnelles en veut davantage. Refus.",
    'use_form': "Ils préfèrent leur formulaire web. Vous avez déjà écrit ; le formulaire et le CAPTCHA restent à faire par vous.",
    'wants_details': "Ils demandent plus de détails avant de supprimer les détails qu'ils détiennent déjà.",
    'refused': "Ils refusent. Répondez une fois ; s'ils refusent encore, la mise en demeure puis l'autorité compétente.",
    'received': "Accusé automatique. Cela ne veut rien dire de plus ; le délai continue.",
    'bounced': "L'adresse est morte. Cherchez une adresse ou un formulaire sur leur propre site.",
    'moved': "Ils demandent une autre adresse. Seule une adresse du même domaine que le courtier est acceptée automatiquement.",
    'unclear': "Je ne sais pas lire cette réponse. Lisez-la vous-même ; n'envoyez ni pièce d'identité ni clic.",
    'stranger': "Cette réponse vient d'une adresse qui n'est pas celle du courtier. Elle n'a pas été appliquée automatiquement.",
}

SOURCE_LABELS = {
    'california registry': 'Registre de Californie',
    'oregon registry': "Registre de l'Oregon",
    'texas registry': 'Registre du Texas',
    'reported, with evidence': 'Courtier signalé (avec preuve)',
    'platform, read on its own pages': 'Plateforme',
    'added by you': 'Ajouté manuellement',
}

WHY_LABELS = {
    'refused twice and ignored the final notice': 'A refusé deux fois et ignoré la mise en demeure',
    'never answered, even after a reminder': "N'a jamais répondu, même après relance",
    'takes requests only through a form that demands an identity document': "N'accepte que via un formulaire exigeant une pièce d'identité",
    'submitted a form and never answered': "A reçu le formulaire mais n'a jamais répondu",
}

MAIL_LABELS = {
    'request': 'Lettre initiale',
    'answer-wants_id': "Réponse — pièce d'identité",
    'answer-wants_details': 'Réponse — détails',
    'answer-refused': 'Réponse — refus',
    'answer-use_form': 'Réponse — formulaire',
    'final-notice': 'Mise en demeure',
    'reminder': 'Relance',
}

REGULATOR_LABELS = {
    'ccpa': 'California Privacy Protection Agency',
    'pipeda': 'Commissariat à la protection de la vie privée du Canada',
    'quebec': "Commission d'accès à l'information du Québec",
    'uk_gdpr': "Information Commissioner's Office (ICO)",
    'gdpr': 'Autorité nationale de protection des données (UE)',
    'lgpd': 'ANPD (Brésil)',
    'nldp': 'Préposé fédéral à la protection des données et à la transparence (PFPDT/FDPIC)',
    'au_privacy': 'Office of the Australian Information Commissioner (OAIC)',
    'us_other': "Attorney General de votre État",
    'policy': '',
}

PRIVACY = {
    'forbidden': [
        'adresse postale',
        'date de naissance',
        'numéro de téléphone',
        "pièce d'identité",
        'photo ou scan de document',
    ],
    'shared': [
        'nom légal complet',
        'adresse(s) e-mail',
        'ville, région et pays',
    ],
    'note': "Le CLI ne demande jamais ces éléments et l'interface n'a aucun champ pour les stocker. Les lettres ne partent que lorsque vous le décidez.",
}

MAIL_HOST_RE = re.compile(r'[A-Za-z0-9._:\[\]-]+')
MAIL_USER_RE = re.compile(r'\S+')
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
URL_RE = re.compile(r'https?://[^\s<>"\']+', re.I)


def startup_origin(public_url):
    """Omit credentials, paths, queries and fragments from startup output."""
    url = urllib.parse.urlsplit(public_url)
    return urllib.parse.urlunsplit((url.scheme, url.netloc.rsplit('@', 1)[-1], '/', '', ''))


def oops_message(message):
    replacements = {
        'Tell me who you are first': "Set up your profile first (name, email, jurisdiction).",
        'Use your full legal name, first and last': 'Enter your full legal name, first and last.',
        'That does not look like an email address': "That email address is not valid.",
        'The other email has to be different from the first one': 'The second email address must differ from the first.',
        'Where you live must be one of': 'Choose a jurisdiction from the list.',
        'A broker needs a name and a privacy email address': "A broker needs a name and a privacy email address.",
        'That reply is empty': 'The reply is empty. Paste what the broker wrote.',
        'cannot tell which request': "I cannot identify the request. Give the req-… reference.",
        'No request with reference': "No request matches that reference.",
        'That letter has not been sent yet': "This letter has not been sent yet.",
        'not waiting on a form': "This request is not waiting on a form.",
        'No privacy law backs this request': "No law backs this request: there is no authority to complain to.",
        'Your email provider refused that password': "Your provider refused the password. Use an app password, not your normal password.",
    }
    for prefix, replacement in replacements.items():
        if prefix in message:
            return replacement
    return message


class UiError(Exception):
    def __init__(self, message, code='bad_request', status=400, detail=None, field=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status
        self.detail = detail
        self.field = field


def fold(value):
    text = unicodedata.normalize('NFKD', str(value or '')).encode('ascii', 'ignore').decode('ascii')
    return ' '.join(text.lower().split())


def _text(value, limit=2000):
    return str(value or '').strip()[:limit]


def _body(value, limit=200000):
    return str(value or '').strip()[:limit]


def _int(value, default, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return max(low, min(high, number))


def _date(stamp):
    try:
        stamp = int(stamp or 0)
    except (TypeError, ValueError):
        return None
    return fdb.day(stamp) if stamp else None


def _days(stamp, now):
    try:
        stamp = int(stamp or 0)
    except (TypeError, ValueError):
        return None
    if not stamp:
        return None
    return int((stamp - now) // fdb.DAY)


def _valid_email(value):
    return bool(EMAIL_RE.fullmatch(str(value or '').strip()))


def _smtp_port():
    return fdb.smtp_port()


def _links(text):
    found = []
    for url in URL_RE.findall(str(text or '')):
        cleaned = url.rstrip('.,);')
        if cleaned not in found:
            found.append(cleaned)
    return found


def _form_waiting(request):
    try:
        return bool(fdb.form_waiting(request))
    except (KeyError, TypeError):
        return False


def _display_state(request):
    if _form_waiting(request):
        return 'form'
    return request.get('state', 'unknown')


def _ensure_state(state):
    if not isinstance(state, dict):
        raise UiError("The state file is not a valid JSON object.", 'state_invalid', 500)
    state.setdefault('profile', None)
    state.setdefault('brokers', {})
    state.setdefault('requests', {})
    if state['profile'] is not None and not isinstance(state['profile'], dict):
        raise UiError("The profile in state.json is invalid.", 'state_invalid', 500)
    if not isinstance(state['brokers'], dict):
        raise UiError("The broker list in state.json is invalid.", 'state_invalid', 500)
    if not isinstance(state['requests'], dict):
        raise UiError("The requests in state.json are invalid.", 'state_invalid', 500)
    for key in ('mail', 'skip', 'learned', 'read'):
        if key in state and not isinstance(state[key], list):
            raise UiError("Invalid key %s in state.json." % key, 'state_invalid', 500)
    return state


class StateStore:
    """Serialize mutations and always reload state from disk."""

    def __init__(self):
        self._lock = threading.RLock()

    @property
    def lock(self):
        return self._lock

    def read(self):
        # state.json is replaced atomically by fdb.save(); reads do not need the
        # mutation lock and can continue while a long SMTP send is running.
        return _ensure_state(fdb.load())

    def mutate(self, action):
        with self._lock:
            with fdb.state_lock():
                state = _ensure_state(fdb.load())
                before = json.dumps(state, sort_keys=True, ensure_ascii=False)
                try:
                    result = action(state)
                except (fdb.Oops, OSError, smtplib.SMTPException):
                    after = json.dumps(state, sort_keys=True, ensure_ascii=False)
                    if after != before:
                        try:
                            fdb.save(state)
                        except OSError:
                            pass
                    raise
                fdb.save(state)
                return result


class UiService:
    def __init__(self, offline=False, read_only=False):
        self.store = StateStore()
        self.offline = bool(offline)
        self.read_only = bool(read_only)

    # ---------------------------------------------------------------- misc

    def health(self):
        return {'ok': True, 'version': fdb.VERSION, 'ui_version': UI_VERSION}

    def _home(self):
        return fdb.home()

    def _mail_file(self):
        return self._home() / 'mail.json'

    def _mail_user(self, profile):
        try:
            return fdb.smtp_user(profile)
        except (KeyError, TypeError):
            return str((profile or {}).get('email', ''))

    def _state_file(self):
        return self._home() / 'state.json'

    def _outbox(self):
        return self._home() / 'outbox'

    def _refresh_pages(self, state):
        if state.get('profile'):
            try:
                fdb.write_send_page(state)
            except (KeyError, OSError, ValueError):
                pass
            try:
                fdb.write_forms_page(state)
            except (KeyError, OSError, ValueError, fdb.Oops):
                pass
        self._secure_outbox()

    def _secure_outbox(self):
        try:
            folder = self._outbox()
            if folder.is_dir():
                os.chmod(folder, 0o700)
                for item in folder.rglob('*'):
                    if item.is_dir():
                        os.chmod(item, 0o700)
                    elif item.is_file():
                        os.chmod(item, 0o600)
        except OSError:
            pass

    def _backup_info(self):
        folder = self._outbox() / 'backups'
        files = sorted(folder.glob('state-*.json')) if folder.is_dir() else []
        return {
            'count': len(files),
            'last': files[-1].name if files else '',
            'folder': str(folder),
        }

    def _backup(self, state, label='manual'):
        folder = self._outbox() / 'backups'
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o700)
        stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
        safe = re.sub(r'[^a-z0-9-]+', '-', str(label).lower()).strip('-') or 'backup'
        name = 'state-%s-%s.json' % (stamp, safe)
        target = folder / name
        counter = 2
        while target.exists():
            name = 'state-%s-%s-%d.json' % (stamp, safe, counter)
            target = folder / name
            counter += 1
        target.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding='utf-8')
        os.chmod(target, 0o600)
        return name

    def state_backup(self):
        def action(state):
            name = self._backup(state, 'manual')
            return {'filename': name, 'backups': self._backup_info()}
        return self.store.mutate(action)

    def _warnings(self, state):
        warnings = []
        state_file = self._state_file()
        if not state_file.exists():
            warnings.append("Aucun state.json pour l'instant : le premier enregistrement le créera.")
        if not state.get('profile'):
            warnings.append("Le profil n'est pas renseigné. Commencez par l'écran Profil.")
        brokers = state.get('brokers', {})
        requests = state.get('requests', {})
        orphan_requests = sum(1 for request in requests.values() if request.get('broker') not in brokers)
        if orphan_requests:
            warnings.append("%s demande(s) pointent vers un courtier absent de state.json." % orphan_requests)
        orphan_mail = sum(1 for item in state.get('mail', []) if item.get('ref') not in requests)
        if orphan_mail:
            warnings.append("%s élément(s) de la file d'envoi pointent vers une demande absente." % orphan_mail)
        try:
            mode = stat.S_IMODE(os.stat(str(state_file)).st_mode)
            if mode & 0o077:
                warnings.append("state.json est lisible par d'autres utilisateurs locaux. Le CLI le remettra en 0600 au prochain enregistrement.")
        except OSError:
            pass
        return warnings

    def _registry_sources(self):
        try:
            shipped = json.loads(fdb.BUNDLED_LIST.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {'credit': '', 'sources': []}
        sources = shipped.get('sources') or {}
        rows = []
        for key in ('ca', 'or', 'tx'):
            source = sources.get(key) or {}
            rows.append({
                'key': key,
                'name': source.get('name', key),
                'page': source.get('page', ''),
                'url': source.get('url', ''),
                'captured': source.get('captured', ''),
                'last_modified': source.get('last_modified', ''),
                'brokers': source.get('brokers', 0),
            })
        return {'credit': shipped.get('credit', ''), 'sources': rows}

    # ---------------------------------------------------------------- meta

    def meta(self):
        state = self.store.read()
        profile = state.get('profile') or {}
        smtp_host = ''
        try:
            smtp_host = fdb.smtp_host(profile) if profile else ''
        except (KeyError, TypeError):
            smtp_host = ''
        imap_host = ''
        if profile:
            try:
                imap_host = fdb.imap_host(profile)
            except (KeyError, TypeError, fdb.Oops):
                imap_host = ''
        registry = self._registry_sources()
        places = self._places()
        return {
            'version': fdb.VERSION,
            'ui_version': UI_VERSION,
            'python': '%s.%s.%s' % tuple(__import__('sys').version_info[:3]),
            'state_home': str(self._home()),
            'state_file': str(self._state_file()),
            'outbox': str(self._outbox()),
            'state_exists': self._state_file().exists(),
            'profile': self._profile_public(state.get('profile')) if state.get('profile') else None,
            'places': places,
            'labels': {
                'states': STATE_LABELS,
                'tones': STATE_TONES,
                'kinds': KIND_LABELS,
                'meanings': KIND_MEANINGS,
                'sources': SOURCE_LABELS,
                'places': PLACE_LABELS,
                'laws': LAW_LABELS,
                'why': WHY_LABELS,
                'mail': MAIL_LABELS,
                'regulators': REGULATOR_LABELS,
            },
            'deadlines': dict(fdb.DEADLINE_DAYS),
            'notice_days': fdb.NOTICE_DAYS,
            'silence_days': fdb.SILENCE_DAYS,
            'again_days': fdb.AGAIN_DAYS,
            'mailto_limit': fdb.MAILTO_LIMIT,
            'privacy': PRIVACY,
            'smtp': {
                'host': smtp_host,
                'known': bool(smtp_host),
                'from': profile.get('email', ''),
                'port': _smtp_port(),
                'help': fdb.SMTP_HELP,
                'offline': self.offline,
            },
            'imap': {
                'host': imap_host,
                'known': bool(imap_host),
            },
            'registry': registry,
            'backups': self._backup_info(),
            'offline': self.offline,
            'read_only': self.read_only,
            'warnings': self._warnings(state),
        }

    def mail_view(self):
        state = self.store.read()
        profile = state.get('profile') or {}
        saved = fdb.mail_settings()
        email = str(profile.get('email') or '')
        domain = email.rsplit('@', 1)[-1].lower() if '@' in email else ''
        guess_host = fdb.FREE_MAIL.get(domain, '')
        guess_imap = guess_host.replace('smtp', 'imap', 1) if guess_host else ''

        def value(key, env_name, default):
            stored = str(saved.get(key) or '').strip()
            if stored:
                return stored, 'file'
            from_env = str(os.environ.get(env_name) or '').strip()
            if from_env:
                return from_env, 'environment'
            if default:
                return str(default), 'auto'
            return '', 'none'

        host, host_source = value('smtp_host', 'FDB_SMTP_HOST', guess_host)
        user, user_source = value('smtp_user', 'FDB_SMTP_USER', email)
        imap, imap_source = value('imap_host', 'FDB_IMAP_HOST', guess_imap)
        port_text, port_source = value('smtp_port', 'FDB_SMTP_PORT', '587')
        try:
            port = int(port_text)
        except (TypeError, ValueError):
            port, port_source = 587, 'auto'
        return {
            'settings': {
                'smtp_host': str(saved.get('smtp_host') or ''),
                'smtp_port': saved.get('smtp_port') or '',
                'smtp_user': str(saved.get('smtp_user') or ''),
                'imap_host': str(saved.get('imap_host') or ''),
            },
            'effective': {'smtp_host': host, 'smtp_port': port, 'smtp_user': user, 'imap_host': imap},
            'sources': {'smtp_host': host_source, 'smtp_port': port_source,
                        'smtp_user': user_source, 'imap_host': imap_source},
            'defaults': {'smtp_host': guess_host, 'smtp_port': 587, 'smtp_user': email, 'imap_host': guess_imap},
            'file': str(self._mail_file()),
            'help': fdb.SMTP_HELP,
            'password_stored': False,
            'password_environment': bool(os.environ.get('FDB_SMTP_PASS')),
            'offline': self.offline,
            'read_only': self.read_only,
        }

    def save_mail_settings(self, data):
        if self.read_only:
            raise UiError("The interface is read-only.", 'read_only', 403)
        file = self._mail_file()
        if data.get('reset'):
            clean = {}
        else:
            clean = {key: value for key, value in fdb.mail_settings().items()
                     if key in ('smtp_host', 'smtp_port', 'smtp_user', 'imap_host')}
            for key in ('smtp_host', 'imap_host'):
                if key not in data:
                    continue
                value = str(data.get(key) or '').strip()
                if not value:
                    clean.pop(key, None)
                    continue
                if len(value) > 255 or not MAIL_HOST_RE.fullmatch(value):
                    raise UiError("Invalid mail server.", 'mail_invalid', 400, field=key)
                clean[key] = value
            if 'smtp_user' in data:
                user = str(data.get('smtp_user') or '').strip()
                if not user:
                    clean.pop('smtp_user', None)
                elif len(user) > 255 or not MAIL_USER_RE.fullmatch(user):
                    raise UiError("Invalid SMTP user.", 'mail_invalid', 400, field='smtp_user')
                else:
                    clean['smtp_user'] = user
            if 'smtp_port' in data:
                port = str(data.get('smtp_port') or '').strip()
                if not port:
                    clean.pop('smtp_port', None)
                else:
                    try:
                        number = int(port)
                    except ValueError:
                        raise UiError('The port must be a number between 1 and 65535.', 'mail_invalid', 400, field='smtp_port')
                    if not 1 <= number <= 65535:
                        raise UiError('The port must be a number between 1 and 65535.', 'mail_invalid', 400, field='smtp_port')
                    clean['smtp_port'] = number
        temporary = file.with_name(file.name + '.tmp')
        try:
            if clean:
                file.parent.mkdir(parents=True, exist_ok=True)
                handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(handle, 'w', encoding='utf-8') as stream:
                    json.dump(clean, stream, indent=1, ensure_ascii=False)
                os.replace(temporary, file)
                try:
                    os.chmod(file, 0o600)
                except OSError:
                    pass
            else:
                try:
                    file.unlink()
                except FileNotFoundError:
                    pass
        except OSError as problem:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise UiError("Could not save mail settings: " + str(problem),
                          'mail_write_failed', 500)
        return self.mail_view()

    def _places(self):
        rows = []
        for key, (label, law) in fdb.PLACES.items():
            name, how = fdb.REGULATOR.get(law, ('', ''))
            rows.append({
                'key': key,
                'label': PLACE_LABELS.get(key, label),
                'cli_label': label,
                'law': law,
                'law_label': LAW_LABELS.get(law, law),
                'law_name': fdb.LAW_NAME.get(law, ''),
                'deadline_days': fdb.DEADLINE_DAYS.get(law, 0),
                'regulator': {
                    'name': name,
                    'label': REGULATOR_LABELS.get(law, name),
                    'how': how,
                    'links': _links(how),
                },
                'tip': fdb.DROP_TIP if key == 'california' else '',
            })
        return rows

    def _profile_public(self, profile):
        if not profile:
            return None
        place = profile.get('place', '')
        law = fdb.PLACES.get(place, ('', 'policy'))[1]
        name, how = fdb.REGULATOR.get(law, ('', ''))
        return {
            'name': profile.get('name', ''),
            'email': profile.get('email', ''),
            'email2': profile.get('email2', ''),
            'city': profile.get('city', ''),
            'region': profile.get('region', ''),
            'country': profile.get('country', ''),
            'place': place,
            'place_label': PLACE_LABELS.get(place, place),
            'law': law,
            'law_label': LAW_LABELS.get(law, law),
            'law_name': fdb.LAW_NAME.get(law, ''),
            'deadline_days': fdb.DEADLINE_DAYS.get(law, 0),
            'where': self._where(profile),
            'regulator': {
                'name': name,
                'label': REGULATOR_LABELS.get(law, name),
                'how': how,
                'links': _links(how),
            },
        }

    def _where(self, profile):
        parts = [profile.get('city', ''), profile.get('region', ''), profile.get('country', '')]
        return ', '.join(part for part in parts if part)

    # ---------------------------------------------------------------- dashboard

    def dashboard(self):
        state = self.store.read()
        now = fdb.now()
        stats = self._stats(state, now)
        profile = self._profile_public(state.get('profile')) if state.get('profile') else None
        requests = list(state.get('requests', {}).values())
        counts = {}
        for request in requests:
            key = _display_state(request)
            counts[key] = counts.get(key, 0) + 1
        by_state = []
        for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
            by_state.append({
                'state': key,
                'label': STATE_LABELS.get(key, 'État inconnu'),
                'tone': STATE_TONES.get(key, 'neutral'),
                'count': count,
            })
        recent = self._recent(state)
        alerts = self._alerts(state, stats, profile)
        tips = []
        if profile:
            try:
                tips = [{'text': text, 'links': _links(text)} for text in fdb.more(state)]
            except (fdb.Oops, KeyError):
                tips = []
            if profile.get('place') == 'california':
                tips.insert(0, {'text': fdb.DROP_TIP, 'links': _links(fdb.DROP_TIP)})
        return {
            'generated_at': now,
            'generated_date': fdb.day(now),
            'profile': profile,
            'stats': stats,
            'by_state': by_state,
            'alerts': alerts,
            'recent': recent,
            'tips': tips,
            'note': "Une lettre envoyée n'est pas une suppression. « Suppression déclarée » signifie que le courtier l'affirme.",
        }

    def _stats(self, state, now):
        brokers = fdb.usable(state.get('brokers', {}))
        data_keys = [key for key in brokers if not key.startswith('app-')]
        app_keys = [key for key in brokers if key.startswith('app-')]
        requests = list(state.get('requests', {}).values())
        skip = set(state.get('skip', []))
        mail = [item for item in state.get('mail', []) if item.get('ref') in state.get('requests', {})]
        waiting = ('sent', 'acknowledged', 'answered')
        awaiting = sum(1 for request in requests if request.get('state') in waiting)
        overdue = sum(1 for request in requests if request.get('state') in waiting and (request.get('due_at') or 0) and (request.get('due_at') or 0) < now)
        reminders_due = 0
        for request in requests:
            broker = brokers.get(request.get('broker')) or {}
            if (request.get('state') in waiting and (request.get('due_at') or 0) and (request.get('due_at') or 0) < now
                    and not request.get('reminded') and broker.get('email')):
                reminders_due += 1
        forms_waiting = sum(1 for request in requests if _form_waiting(request))
        asked_keys = {request.get('broker') for request in requests if request.get('broker') in brokers}
        return {
            'brokers_total': len(data_keys),
            'platforms_total': len(app_keys),
            'brokers_with_email': sum(1 for key in data_keys if brokers[key].get('email')),
            'brokers_form_only': sum(1 for key in data_keys if not brokers[key].get('email') and fdb.form_url(brokers[key])),
            'brokers_no_contact': sum(1 for key in data_keys if not brokers[key].get('email') and not fdb.form_url(brokers[key])),
            'brokers_skipped': sum(1 for key in data_keys if key in skip),
            'brokers_asked': len(asked_keys),
            'brokers_not_asked': len(set(data_keys) - asked_keys - skip),
            'letters_total': len(requests),
            'letters_draft': sum(1 for request in requests if request.get('state') == 'draft' and request.get('via') != 'form'),
            'forms_draft': sum(1 for request in requests if request.get('state') == 'draft' and request.get('via') == 'form'),
            'forms_waiting': forms_waiting,
            'forms_submitted': sum(1 for request in requests if (request.get('sent_at') or 0) > 0 and request.get('via') == 'form'),
            'sent_total': sum(1 for request in requests if (request.get('sent_at') or 0) > 0),
            'sent_email': sum(1 for request in requests if (request.get('sent_at') or 0) > 0 and request.get('via') != 'form'),
            'awaiting_reply': awaiting,
            'overdue': overdue,
            'reminders_due': reminders_due,
            'followups_waiting': len(mail),
            'unsent_total': len(self._unsent(state)),
            'done_declared': sum(1 for request in requests if request.get('state') == 'done'),
            'no_record': sum(1 for request in requests if request.get('state') == 'no_record'),
            'refused': sum(1 for request in requests if request.get('state') == 'refused'),
            'id_wall': sum(1 for request in requests if request.get('state') == 'id_wall'),
            'bounced': sum(1 for request in requests if request.get('state') == 'bounced'),
            'complaints_ready': self._complaints_ready(state, brokers, requests, now),
        }

    def _complaints_ready(self, state, brokers, requests, now):
        count = 0
        for request in requests:
            law = request.get('law', 'policy')
            regulator = fdb.REGULATOR.get(law, ('', ''))[0]
            if not regulator:
                continue
            broker = brokers.get(request.get('broker')) or {}
            if request.get('state') == 'id_wall':
                count += 1
            elif ('final_notice' in request.get('answers', []) and (request.get('notice_due') or 0) < now
                  and request.get('state') not in ('done', 'no_record')):
                count += 1
            elif (request.get('state') in ('sent', 'acknowledged', 'answered') and broker.get('email')
                  and request.get('reminded') and request['reminded'] + fdb.SILENCE_DAYS * fdb.DAY < now):
                count += 1
        count += len(self._form_silence_complaints(state, brokers, requests, now))
        return count

    def _form_silence_complaints(self, state, brokers, requests, now):
        """Requests submitted only through a form have no e-mail address for a reminder.

        The CLI cannot chase them by e-mail, so the UI surfaces a manual complaint
        route once the silence period has passed. Nothing is written by this helper.
        """
        found = []
        for request in requests:
            broker = brokers.get(request.get('broker')) or {}
            if broker.get('email'):
                continue
            if request.get('state') not in ('sent', 'acknowledged', 'answered'):
                continue
            if request.get('reminded'):
                continue
            due = request.get('due_at') or 0
            if not due or due + fdb.SILENCE_DAYS * fdb.DAY >= now:
                continue
            law = request.get('law', 'policy')
            regulator, how = fdb.REGULATOR.get(law, ('', ''))
            if not regulator:
                continue
            found.append({
                'ref': request.get('ref', ''),
                'broker': broker.get('name') or request.get('broker') or 'Courtier inconnu',
                'why': 'submitted a form and never answered',
                'regulator': regulator,
                'how': how,
                'include': "Votre demande de formulaire, la date de soumission, une capture de la page de confirmation et toute réponse du courtier.",
                'manual': True,
            })
        return found

    def _alerts(self, state, stats, profile):
        alerts = []
        if not profile:
            alerts.append({'code': 'no_profile', 'level': 'error', 'message': "Renseignez votre profil pour commencer.", 'action': 'profile'})
        if not stats['brokers_total']:
            alerts.append({'code': 'no_brokers', 'level': 'info', 'message': "Importez la liste des courtiers pour commencer.", 'action': 'brokers'})
        if stats['reminders_due']:
            alerts.append({'code': 'reminders_due', 'level': 'warning', 'message': "%s relance(s) à préparer." % stats['reminders_due'], 'action': 'chase'})
        if stats['forms_waiting']:
            alerts.append({'code': 'forms_waiting', 'level': 'info', 'message': "%s formulaire(s) à remplir." % stats['forms_waiting'], 'action': 'forms'})
        if stats['unsent_total']:
            alerts.append({'code': 'unsent', 'level': 'warning', 'message': "%s lettre(s)/réponse(s) en file d'envoi." % stats['unsent_total'], 'action': 'send'})
        if stats['id_wall']:
            alerts.append({'code': 'id_wall', 'level': 'danger', 'message': "%s demande(s) bloquée(s) par une exigence de pièce d'identité." % stats['id_wall'], 'action': 'replies'})
        if stats['complaints_ready']:
            alerts.append({'code': 'complaints_ready', 'level': 'danger', 'message': "%s plainte(s) possible(s) auprès d'une autorité." % stats['complaints_ready'], 'action': 'chase'})
        if self.offline:
            alerts.append({'code': 'offline', 'level': 'info', 'message': "Mode hors ligne : la liste livrée est utilisée et l'envoi SMTP est désactivé.", 'action': 'settings'})
        return alerts

    def _recent(self, state):
        requests = state.get('requests', {})
        brokers = state.get('brokers', {})
        rows = []
        for index, (ref, request) in enumerate(requests.items()):
            activity = max(
                request.get('sent_at') or 0,
                request.get('reminded') or 0,
                request.get('notice_due') or 0,
                self._last_log_stamp(request),
            )
            broker = brokers.get(request.get('broker')) or {}
            rows.append((activity, index, ref, request, broker))
        rows.sort(key=lambda row: (row[0], row[1]), reverse=True)
        recent = []
        for activity, index, ref, request, broker in rows[:8]:
            recent.append({
                'ref': ref,
                'broker': broker.get('name') or request.get('broker') or 'Courtier inconnu',
                'state': _display_state(request),
                'state_label': STATE_LABELS.get(_display_state(request), 'État inconnu'),
                'state_tone': STATE_TONES.get(_display_state(request), 'neutral'),
                'date': _date(activity),
                'last_log': (request.get('log') or [''])[-1],
            })
        return recent

    def _last_log_stamp(self, request):
        logs = request.get('log') or []
        if not logs:
            return 0
        try:
            import time as _time
            return int(_time.mktime(_time.strptime(str(logs[-1])[:10], '%Y-%m-%d')))
        except (TypeError, ValueError, OverflowError):
            return 0

    # ---------------------------------------------------------------- profile

    def profile_view(self):
        state = self.store.read()
        profile = state.get('profile')
        tips = []
        if profile:
            try:
                tips = [{'text': text, 'links': _links(text)} for text in fdb.more(state)]
            except (fdb.Oops, KeyError):
                tips = []
            if profile.get('place') == 'california':
                tips.insert(0, {'text': fdb.DROP_TIP, 'links': _links(fdb.DROP_TIP)})
        return {
            'profile': self._profile_public(profile) if profile else None,
            'places': self._places(),
            'selected': self._profile_public(profile) if profile else None,
            'privacy': PRIVACY,
            'tips': tips,
            'warnings': self._warnings(state),
            'note': "Modifier le profil ne réécrit pas les lettres déjà générées. Les nouvelles demandes utiliseront la nouvelle juridiction.",
        }

    def save_profile(self, data):
        name = _text(data.get('name'), 200)
        email = _text(data.get('email'), 320)
        email2 = _text(data.get('email2'), 320)
        city = _text(data.get('city'), 200)
        region = _text(data.get('region'), 200)
        country = _text(data.get('country'), 200)
        place = _text(data.get('place'), 40)

        def action(state):
            fdb.set_profile(state, name, email, city, region, country, place, email2)
            self._refresh_pages(state)
            return state.get('profile')

        self.store.mutate(action)
        return self.profile_view()

    # ---------------------------------------------------------------- brokers

    def _asked_keys(self, state, forms=False):
        now = fdb.now()
        asked = set()
        for request in state.get('requests', {}).values():
            if forms or request.get('state') not in ('done', 'no_record') or (request.get('sent_at') or 0) > now - fdb.AGAIN_DAYS * fdb.DAY:
                asked.add(request.get('broker'))
        return asked

    def _latest_requests(self, state):
        latest, counts = {}, {}
        for ref, request in state.get('requests', {}).items():
            key = request.get('broker')
            latest[key] = (ref, request)
            counts[key] = counts.get(key, 0) + 1
        return latest, counts

    def _broker_row(self, state, key, broker, latest, counts, skip, asked, profile_place):
        request = latest.get(key)
        ref, current = request if request else (None, None)
        if key in skip:
            status = 'skipped'
        elif current:
            status = _display_state(current)
        else:
            status = 'not_asked'
        email = broker.get('email', '')
        form_url = fdb.form_url(broker)
        kind = self._broker_kind(key)
        if not profile_place:
            blocked = 'profile_required'
        elif key in skip:
            blocked = 'skipped'
        elif key in asked:
            blocked = 'already_asked'
        elif key.startswith('app-'):
            blocked = 'platform_requires_name'
        elif profile_place not in broker.get('only', fdb.PLACES):
            blocked = 'wrong_jurisdiction'
        elif not email and not form_url:
            blocked = 'no_contact'
        else:
            blocked = ''
        return {
            'key': key,
            'name': broker.get('name', key),
            'email': email,
            'website': broker.get('website', ''),
            'rights_url': broker.get('rights_url', ''),
            'form_url': form_url,
            'delete_url': broker.get('delete_url', ''),
            'export_url': broker.get('export_url', ''),
            'source': broker.get('source', ''),
            'needs_review': bool(broker.get('needs_review')),
            'source_label': SOURCE_LABELS.get(broker.get('source', ''), broker.get('source', '')),
            'kind': kind,
            'only': broker.get('only', []),
            'skipped': key in skip,
            'status': status,
            'status_label': self._broker_status_label(status),
            'contact': 'email' if email else 'form' if form_url else 'none',
            'eligible': not blocked,
            'blocked_reason': blocked,
            'request': self._request_brief(state, ref, current) if current else None,
            'request_count': counts.get(key, 0),
        }

    def _broker_kind(self, key):
        if key.startswith('app-'):
            return 'platform'
        if key.startswith('more-'):
            return 'reported'
        if key.startswith('me-'):
            return 'manual'
        return 'broker'

    def _broker_status_label(self, status):
        if status == 'not_asked':
            return 'Non contacté'
        if status == 'skipped':
            return 'Exclu'
        return STATE_LABELS.get(status, 'État inconnu')

    def _request_brief(self, state, ref, request):
        if not request:
            return None
        due = request.get('due_at') or 0
        displayed = _display_state(request)
        return {
            'ref': ref,
            'state': displayed,
            'state_label': STATE_LABELS.get(displayed, 'État inconnu'),
            'state_tone': STATE_TONES.get(displayed, 'neutral'),
            'due_date': _date(due),
            'overdue': bool(due and due < fdb.now() and request.get('state') in ('sent', 'acknowledged', 'answered')),
        }

    def list_brokers(self, query):
        state = self.store.read()
        limit = _int(query.get('limit'), 50, 1, 200)
        offset = _int(query.get('offset'), 0, 0, 1000000)
        q = fold(query.get('q', ''))
        source = str(query.get('source', '') or '')
        kind = str(query.get('kind', '') or '')
        contact = str(query.get('contact', '') or '')
        status_filter = str(query.get('status', '') or '')
        sort = str(query.get('sort', 'name') or 'name')
        brokers = fdb.usable(state.get('brokers', {}))
        skip = set(state.get('skip', []))
        latest, counts = self._latest_requests(state)
        asked = self._asked_keys(state)
        profile_place = (state.get('profile') or {}).get('place', '')
        base = []
        for key, broker in brokers.items():
            if q and q not in fold(broker.get('name', '')) and q not in fold(broker.get('email', '')):
                continue
            base.append(self._broker_row(state, key, broker, latest, counts, skip, asked, profile_place))
        facets = self._broker_facets(base)
        items = base
        if source:
            items = [item for item in items if item['source'] == source]
        if kind:
            items = [item for item in items if item['kind'] == kind]
        if contact:
            items = [item for item in items if item['contact'] == contact]
        if status_filter:
            items = [item for item in items if self._match_broker_status(item, status_filter)]
        reverse = sort.startswith('-')
        items.sort(key=lambda item: fold(item['name']), reverse=reverse)
        return {
            'total': len(brokers),
            'matching': len(items),
            'offset': offset,
            'limit': limit,
            'items': items[offset:offset + limit],
            'facets': facets,
        }

    def _match_broker_status(self, item, wanted):
        status = item['status']
        if wanted == 'not_asked':
            return status == 'not_asked'
        if wanted == 'waiting':
            return status in ('sent', 'acknowledged', 'answered')
        if wanted == 'closed':
            return status in ('done', 'no_record', 'bounced')
        if wanted == 'form':
            return status == 'form'
        if wanted == 'refused':
            return status in ('refused', 'id_wall')
        return status == wanted

    def _broker_facets(self, items):
        sources, kinds, contacts, statuses = {}, {}, {}, {}
        for item in items:
            sources[item['source']] = sources.get(item['source'], 0) + 1
            kinds[item['kind']] = kinds.get(item['kind'], 0) + 1
            contacts[item['contact']] = contacts.get(item['contact'], 0) + 1
            statuses[item['status']] = statuses.get(item['status'], 0) + 1
        def rows(mapping, labels):
            return [{'value': key, 'label': labels.get(key, key), 'count': count} for key, count in sorted(mapping.items())]
        return {
            'sources': rows(sources, SOURCE_LABELS),
            'kinds': rows(kinds, {'broker': 'Courtier', 'reported': 'Signalé', 'platform': 'Plateforme', 'manual': 'Manuel'}),
            'contacts': rows(contacts, {'email': 'E-mail', 'form': 'Formulaire', 'none': 'Aucun contact'}),
            'statuses': rows(statuses, {'not_asked': 'Non contacté', 'skipped': 'Exclu', **STATE_LABELS}),
        }

    def platforms(self, query):
        state = self.store.read()
        q = fold(query.get('q', ''))
        items = []
        for key, broker in sorted(state.get('brokers', {}).items(), key=lambda item: fold(item[1].get('name', ''))):
            if not key.startswith('app-'):
                continue
            if q and q not in fold(broker.get('name', '')):
                continue
            items.append({
                'key': key,
                'name': broker.get('name', key),
                'email': broker.get('email', ''),
                'website': broker.get('website', ''),
                'privacy_page': fdb.form_url(broker),
                'export_url': broker.get('export_url', ''),
                'delete_url': broker.get('delete_url', ''),
                'letter': 'letters --match "%s"' % broker.get('name', '') if broker.get('email') else "aucune adresse de confidentialité publiée ; utilisez leur page",
            })
        return {'total': len(items), 'items': items}

    def preview_generate(self, data):
        state = self.store.read()
        limit = _int(data.get('limit'), 20, 1, 100)
        match = _text(data.get('match'), 200)
        forms = bool(data.get('forms'))
        items = self._eligible_items(state, limit, match, forms)
        counts = {'eligible': len(items)}
        return {'items': items, 'counts': counts, 'forms': forms}

    def _eligible_items(self, state, limit, match, forms):
        profile = state.get('profile')
        if not profile:
            raise UiError("Set up your profile first.", 'profile_required', 409, 'Tell me who you are first: run "setup".')
        asked = self._asked_keys(state, forms=forms)
        skipped = set(state.get('skip', []))
        want = fold(match)
        place = profile.get('place', '')
        rows = []
        for key, broker in sorted(state.get('brokers', {}).items(), key=lambda item: fold(item[1].get('name', ''))):
            if len(rows) >= limit:
                break
            if key in asked or key in skipped:
                continue
            if want and want not in fold(broker.get('name', '')):
                continue
            if key.startswith('app-') and not want:
                continue
            if place not in broker.get('only', fdb.PLACES):
                continue
            if forms:
                if broker.get('email') or not fdb.form_url(broker):
                    continue
            else:
                if not broker.get('email'):
                    continue
            rows.append({
                'key': key,
                'name': broker.get('name', key),
                'email': broker.get('email', ''),
                'form_url': fdb.form_url(broker),
                'kind': self._broker_kind(key),
                'source': broker.get('source', ''),
            })
        return rows

    def generate(self, data):
        limit = _int(data.get('limit'), 20, 1, 100)
        match = _text(data.get('match'), 200)
        forms = bool(data.get('forms'))
        everything = bool(data.get('everything'))
        if everything:
            if forms:
                raise UiError("“Delete everything” does not apply to forms.", 'everything_forms', 400)
            if not match:
                raise UiError("“Delete everything” requires naming a platform.", 'everything_requires_name', 400)
            eligible = self._eligible_items(self.store.read(), limit, match, forms=False)
            if not eligible or any(item['kind'] != 'platform' for item in eligible):
                raise UiError("“Delete everything” only applies to a platform named explicitly.", 'everything_platform_only', 400)

        def action(state):
            if forms:
                made = fdb.prepare_forms(state, limit)
            else:
                made = fdb.prepare(state, limit, match, everything=everything)
            self._refresh_pages(state)
            return made

        made = self.store.mutate(action)
        letters = []
        for request in made:
            broker = self.store.read().get('brokers', {}).get(request.get('broker')) or {}
            letters.append({
                'ref': request.get('ref'),
                'broker': broker.get('name') or request.get('broker'),
                'to': broker.get('email', ''),
                'subject': request.get('subject', ''),
                'via': request.get('via', 'email'),
                'form_url': fdb.form_url(broker),
            })
        return {'written': len(letters), 'letters': letters, 'forms': forms}

    def import_brokers(self, data):
        mode = str(data.get('mode', 'bundled') or 'bundled')
        if mode == 'live' and self.offline:
            raise UiError("Offline mode forbids network refresh.", 'offline', 403)
        if mode == 'live':
            counts = self.store.mutate(lambda state: fdb.load_brokers(state))
        else:
            counts = self.store.mutate(self._import_bundled)
        state = self.store.read()
        total = len(fdb.usable(state.get('brokers', {})))
        return {**counts, 'total': total, 'credit': fdb.REGISTRY_CREDIT}

    def _import_bundled(self, state):
        try:
            shipped = json.loads(fdb.BUNDLED_LIST.read_text(encoding='utf-8'))
        except (OSError, ValueError) as problem:
            raise UiError("Cannot read the bundled list: %s" % problem, 'bundled_list_missing', 500)
        # Reuse the CLI's merge/deduplication rules without any network call:
        # every source is kept from the shipped file, and newly reported brokers
        # are merged from more_brokers.json / platforms.json.
        try:
            data, _problems = fdb.gather(shipped, fetcher=lambda url, known=None: (None, known), conditional=False)
            found = fdb.usable(data.get('brokers') or {})
        except (OSError, ValueError, fdb.Oops) as problem:
            raise UiError("Cannot read the bundled list: %s" % problem, 'bundled_list_missing', 500)
        counts = fdb.take(state, found)
        counts['from'] = "la liste livrée avec l'outil"
        return counts

    def add_broker(self, data):
        name = _text(data.get('name'), 200)
        email = _text(data.get('email'), 320)
        website = _text(data.get('website'), 300)

        def action(state):
            key = fdb.add_broker(state, name, email, website)
            return key

        key = self.store.mutate(action)
        state = self.store.read()
        broker = state.get('brokers', {}).get(key) or {}
        return {'key': key, 'broker': {'key': key, 'name': broker.get('name', name), 'email': broker.get('email', email), 'website': broker.get('website', website)}}

    def skip_brokers(self, data):
        undo = bool(data.get('undo'))
        text = _text(data.get('text'), 200)
        keys = data.get('keys') or []
        if not isinstance(keys, list):
            keys = []
        if not text and not keys:
            raise UiError("Enter a name or broker keys.", 'skip_empty', 400)

        def action(state):
            if not undo:
                self._backup(state, 'before-skip')
            if keys:
                names = self._skip_keys(state, keys, undo)
                result = {'brokers': names, 'skipped_now': not undo}
            else:
                result = fdb.skip_brokers(state, text, undo)
            self._refresh_pages(state)
            return result

        return self.store.mutate(action)

    def _skip_keys(self, state, keys, undo):
        keys = [key for key in keys if key in state.get('brokers', {})]
        skipped = set(state.get('skip', []))
        skipped = skipped - set(keys) if undo else skipped | set(keys)
        state['skip'] = sorted(skipped)
        if not undo:
            for ref in [ref for ref, request in state.get('requests', {}).items()
                        if request.get('broker') in keys and request.get('state') == 'draft' and not request.get('sent_at')]:
                del state['requests'][ref]
        return sorted(state['brokers'][key].get('name', key) for key in keys)

    # ---------------------------------------------------------------- requests

    def list_requests(self, query):
        state = self.store.read()
        limit = _int(query.get('limit'), 50, 1, 200)
        offset = _int(query.get('offset'), 0, 0, 1000000)
        wanted = str(query.get('state', '') or '')
        group = str(query.get('filter', '') or '')
        q = fold(query.get('q', ''))
        broker_filter = str(query.get('broker', '') or '')
        sort = str(query.get('sort', 'due') or 'due')
        rows = []
        for ref, request in state.get('requests', {}).items():
            broker = state.get('brokers', {}).get(request.get('broker')) or {}
            if wanted and request.get('state') != wanted:
                continue
            if group and not self._request_group_match(request, group):
                continue
            if broker_filter and request.get('broker') != broker_filter:
                continue
            if q and q not in fold(ref) and q not in fold(request.get('subject', '')) and q not in fold(broker.get('name', '')):
                continue
            rows.append(self._request_public(state, ref, request, detail=False))
        reverse = sort.startswith('-')
        key = sort.lstrip('-')
        if key == 'due':
            rows.sort(key=lambda row: (row.get('due_at') or 0) if row.get('due_at') else 10 ** 18, reverse=reverse)
        elif key == 'broker':
            rows.sort(key=lambda row: fold(row['broker']['name']), reverse=reverse)
        elif key == 'state':
            rows.sort(key=lambda row: row['state'], reverse=reverse)
        else:
            rows.sort(key=lambda row: row['ref'], reverse=reverse)
        facets = {}
        for request in state.get('requests', {}).values():
            state_key = request.get('state', 'unknown')
            facets[state_key] = facets.get(state_key, 0) + 1
        return {
            'total': len(state.get('requests', {})),
            'matching': len(rows),
            'offset': offset,
            'limit': limit,
            'items': rows[offset:offset + limit],
            'facets': [{'value': key, 'label': STATE_LABELS.get(key, 'État inconnu'), 'count': count} for key, count in sorted(facets.items())],
        }

    def _request_group_match(self, request, group):
        state = request.get('state', '')
        if group == 'waiting':
            return state in ('sent', 'acknowledged', 'answered')
        if group == 'forms':
            return _form_waiting(request)
        if group == 'overdue':
            due = request.get('due_at') or 0
            return state in ('sent', 'acknowledged', 'answered') and due and due < fdb.now()
        if group == 'closed':
            return state in ('done', 'no_record', 'bounced')
        if group == 'refused':
            return state in ('refused', 'id_wall')
        return state == group

    def get_request(self, ref):
        state = self.store.read()
        request = state.get('requests', {}).get(ref)
        if not request:
            raise UiError("No request with reference %s." % ref, 'request_not_found', 404)
        return self._request_public(state, ref, request, detail=True)

    def _request_public(self, state, ref, request, detail=False):
        broker_key = request.get('broker')
        broker = state.get('brokers', {}).get(broker_key) or {}
        law = request.get('law', 'policy')
        regulator_name, regulator_how = fdb.REGULATOR.get(law, ('', ''))
        now = fdb.now()
        due = request.get('due_at') or 0
        pending = any(item.get('ref') == ref for item in state.get('mail', []))
        row = {
            'ref': ref,
            'broker_key': broker_key,
            'broker': {
                'key': broker_key,
                'name': broker.get('name') or broker_key or 'Courtier inconnu',
                'email': broker.get('email', ''),
                'website': broker.get('website', ''),
                'form_url': fdb.form_url(broker) if broker else '',
                'source': broker.get('source', ''),
                'source_label': SOURCE_LABELS.get(broker.get('source', ''), broker.get('source', '')),
            },
            'law': law,
            'law_label': LAW_LABELS.get(law, law),
            'law_name': fdb.LAW_NAME.get(law, ''),
            'deadline_days': fdb.DEADLINE_DAYS.get(law, 0),
            'regulator': {
                'name': regulator_name,
                'label': REGULATOR_LABELS.get(law, regulator_name),
                'how': regulator_how,
                'links': _links(regulator_how),
            },
            'state': request.get('state', 'unknown'),
            'state_label': STATE_LABELS.get(_display_state(request), 'État inconnu'),
            'state_tone': STATE_TONES.get(_display_state(request), 'neutral'),
            'subject': request.get('subject', ''),
            'sent_at': request.get('sent_at') or 0,
            'sent_date': _date(request.get('sent_at')),
            'due_at': due,
            'due_date': _date(due),
            'due_in_days': _days(due, now),
            'notice_due': request.get('notice_due') or 0,
            'notice_date': _date(request.get('notice_due')),
            'reminded': request.get('reminded') or 0,
            'reminded_date': _date(request.get('reminded')),
            'answers': list(request.get('answers', [])),
            'answer_labels': [KIND_LABELS.get(kind, kind) for kind in request.get('answers', [])],
            'via': request.get('via') or 'email',
            'pending_followup': pending,
            'form_waiting': _form_waiting(request),
            'overdue': bool(due and due < now and request.get('state') in ('sent', 'acknowledged', 'answered')),
            'next_action': self._next_action(request, broker, now),
            'can_edit': request.get('state') == 'draft' and not request.get('sent_at'),
            'can_mark_sent': request.get('state') in ('draft', 'form'),
            'can_noid': _form_waiting(request) or request.get('via') == 'form',
        }
        if detail:
            row['body'] = request.get('body', '')
            row['log'] = list(request.get('log', []))
            row['mail'] = [self._mail_public(item) for item in state.get('mail', []) if item.get('ref') == ref]
            row['draft_available'] = bool(request.get('draft') and Path(request['draft']).is_file())
            row['mailto'] = self._mailto(broker.get('email', ''), request.get('subject', ''), request.get('body', ''))
            row['gmail_url'] = self._gmail(broker.get('email', ''), request.get('subject', ''), request.get('body', ''))
        return row

    def _mail_public(self, item):
        return {
            'ref': item.get('ref', ''),
            'label': item.get('label', ''),
            'label_text': MAIL_LABELS.get(item.get('label', ''), item.get('label', '')),
            'to': item.get('to', ''),
            'subject': item.get('subject', ''),
            'body': item.get('body', ''),
            'mailto': self._mailto(item.get('to', ''), item.get('subject', ''), item.get('body', '')),
            'gmail_url': self._gmail(item.get('to', ''), item.get('subject', ''), item.get('body', '')),
        }

    def _next_action(self, request, broker, now):
        state = request.get('state')
        if state == 'draft':
            return {'code': 'send', 'label': 'Remplir le formulaire' if request.get('via') == 'form' else 'Envoyer la lettre'}
        if state == 'form':
            return {'code': 'form', 'label': 'Remplir le formulaire'}
        if state in ('sent', 'acknowledged', 'answered'):
            due = request.get('due_at') or 0
            if due and due < now:
                if not request.get('reminded'):
                    if broker.get('email'):
                        return {'code': 'remind', 'label': 'Préparer une relance'}
                    return {'code': 'wait', 'label': "En retard — pas d'adresse e-mail"}
                return {'code': 'wait', 'label': 'Relance envoyée — en attente'}
            return {'code': 'wait', 'label': 'En attente de réponse'}
        if state == 'refused':
            if 'final_notice' in request.get('answers', []):
                if (request.get('notice_due') or 0) < now:
                    return {'code': 'complain', 'label': 'Déposer une plainte'}
                return {'code': 'wait', 'label': "Attendre l'échéance de la mise en demeure"}
            return {'code': 'reply', 'label': 'Répondre au refus'}
        if state == 'id_wall':
            return {'code': 'complain', 'label': 'Déposer une plainte'}
        if state == 'bounced':
            return {'code': 'form', 'label': 'Chercher une autre adresse'}
        if state == 'done':
            return {'code': 'closed', 'label': 'Clôturé — suppression déclarée'}
        if state == 'no_record':
            return {'code': 'closed', 'label': 'Clôturé — aucune donnée'}
        return {'code': 'view', 'label': 'Vérifier la demande'}

    def _mailto(self, to, subject, body):
        if not _valid_email(to):
            return None
        href, too_long = fdb.mail_link(to, subject or '', body or '')
        return {'href': href, 'too_long': bool(too_long)}

    def _gmail(self, to, subject, body):
        if not _valid_email(to):
            return None
        return fdb.gmail_link(to, subject or '', body or '')

    def edit_draft(self, ref, data):
        subject = _text(data.get('subject'), 500)
        body = _body(data.get('body'), 200000)
        if not subject:
            raise UiError("The subject cannot be empty.", 'draft_subject_empty', 400)
        if not body:
            raise UiError("The letter body cannot be empty.", 'draft_body_empty', 400)

        def action(state):
            request = state.get('requests', {}).get(ref)
            if not request:
                raise UiError("No request with reference %s." % ref, 'request_not_found', 404)
            if request.get('state') != 'draft' or request.get('sent_at'):
                raise UiError("This letter can no longer be edited.", 'request_not_draft', 409)
            profile = state.get('profile')
            if not profile:
                raise UiError("Set up your profile first.", 'profile_required', 409)
            if request.get('via') == 'form':
                request.update(subject=subject, body=body)
            else:
                broker = state.get('brokers', {}).get(request.get('broker')) or {}
                if not broker.get('email'):
                    raise UiError("This broker has no email address.", 'no_email', 409)
                path = fdb.write_draft(profile, broker['email'], subject, body, ref, 'request')
                request.update(subject=subject, body=body, draft=path)
            fdb.log(request, 'Letter edited in the UI.')
            self._refresh_pages(state)
            return ref

        self.store.mutate(action)
        return self.get_request(ref)

    def mark_sent(self, data):
        refs = data.get('refs') or []
        if not isinstance(refs, list):
            refs = []
        all_drafts = bool(data.get('all'))

        def action(state):
            if all_drafts:
                self._backup(state, 'before-mark-all')
                done = fdb.record_sent(state, ['all'])
            else:
                refs_clean = [str(ref) for ref in refs if str(ref) in state.get('requests', {})]
                done = fdb.mark_sent(state, refs_clean)
            self._refresh_pages(state)
            return done

        done = self.store.mutate(action)
        state = self.store.read()
        return {'marked_sent': done, 'remaining': len(self._unsent(state)), 'all': all_drafts}

    def noid(self, ref):
        def action(state):
            result = fdb.form_demands_id(state, ref)
            self._refresh_pages(state)
            return result

        result = self.store.mutate(action)
        answer = result.get('answer')
        if answer:
            answer = dict(answer)
            answer['mailto'] = self._mailto(answer.get('to', ''), answer.get('subject', ''), answer.get('body', ''))
            answer['gmail_url'] = self._gmail(answer.get('to', ''), answer.get('subject', ''), answer.get('body', ''))
            answer['draft_available'] = bool(answer.get('draft') and Path(answer['draft']).is_file())
            answer.pop('draft', None)
        result['answer'] = answer
        result['request'] = self.get_request(ref)
        return result

    # ---------------------------------------------------------------- follow-ups

    def edit_mail(self, ref, label, data):
        label = _text(label, 80)
        if not label or label == 'request':
            raise UiError("This action only applies to queued replies and reminders.", 'mail_kind_invalid', 400)
        subject = _text(data.get('subject'), 500)
        body = _body(data.get('body'), 200000)
        if not subject:
            raise UiError("The subject cannot be empty.", 'mail_subject_empty', 400)
        if not body:
            raise UiError("The message body cannot be empty.", 'mail_body_empty', 400)

        def action(state):
            items = [item for item in state.get('mail', []) if item.get('ref') == ref and item.get('label') == label]
            if len(items) != 1:
                raise UiError("This follow-up is no longer in the send queue.", 'mail_not_found', 404)
            profile = state.get('profile')
            if not profile:
                raise UiError("Set up your profile first.", 'profile_required', 409)
            item = items[0]
            if not _valid_email(item.get('to', '')):
                raise UiError("This follow-up has no valid recipient.", 'mail_recipient_invalid', 409)
            fdb.write_draft(profile, item['to'], subject, body, ref, label)
            item.update(subject=subject, body=body)
            request = state.get('requests', {}).get(ref)
            if request:
                fdb.log(request, 'Follow-up edited in the UI.')
            self._refresh_pages(state)
            return item

        item = self.store.mutate(action)
        return {'ref': ref, 'label': label, 'subject': item.get('subject', ''), 'body': item.get('body', ''), 'to': item.get('to', '')}

    def remove_mail(self, ref, label):
        label = _text(label, 80)
        if not label or label == 'request':
            raise UiError("This action only applies to queued replies and reminders.", 'mail_kind_invalid', 400)

        def action(state):
            items = [item for item in state.get('mail', []) if item.get('ref') == ref and item.get('label') == label]
            if len(items) != 1:
                raise UiError("This follow-up is no longer in the send queue.", 'mail_not_found', 404)
            self._backup(state, 'before-remove-follow-up')
            state['mail'] = [item for item in state.get('mail', []) if not (item.get('ref') == ref and item.get('label') == label)]
            request = state.get('requests', {}).get(ref)
            if request:
                fdb.log(request, 'Follow-up removed from the UI.')
            self._refresh_pages(state)
            return {'ref': ref, 'label': label, 'remaining': len(self._unsent(state))}

        return self.store.mutate(action)

    # ---------------------------------------------------------------- sending

    def _unsent(self, state):
        requests = state.get('requests', {})
        brokers = state.get('brokers', {})
        items = []
        for ref, request in requests.items():
            if request.get('state') == 'draft' and request.get('via') != 'form':
                broker = brokers.get(request.get('broker')) or {}
                to = broker.get('email', '')
                if to:
                    items.append({
                        'ref': ref,
                        'label': 'request',
                        'to': to,
                        'subject': request.get('subject', ''),
                        'body': request.get('body', ''),
                        'broker': broker.get('name') or request.get('broker') or ref,
                    })
        for item in state.get('mail', []):
            request = requests.get(item.get('ref'))
            if not request:
                continue
            broker = brokers.get(request.get('broker')) or {}
            items.append({
                'ref': item.get('ref'),
                'label': item.get('label', 'followup'),
                'to': item.get('to', ''),
                'subject': item.get('subject', ''),
                'body': item.get('body', ''),
                'broker': broker.get('name') or request.get('broker') or item.get('ref'),
            })
        return items

    def send_view(self):
        state = self.store.read()
        profile = state.get('profile') or {}
        items = []
        for item in self._unsent(state):
            request = state.get('requests', {}).get(item.get('ref')) or {}
            items.append({
                'id': item.get('ref') + ':' + item.get('label', ''),
                'ref': item.get('ref'),
                'label': item.get('label', ''),
                'label_text': MAIL_LABELS.get(item.get('label', ''), item.get('label', '')),
                'broker': item.get('broker', ''),
                'to': item.get('to', ''),
                'subject': item.get('subject', ''),
                'body': item.get('body', ''),
                'request_state': request.get('state', ''),
                'request_state_label': STATE_LABELS.get(request.get('state'), 'État inconnu'),
                'sendable': _valid_email(item.get('to', '')),
                'mailto': self._mailto(item.get('to', ''), item.get('subject', ''), item.get('body', '')),
                'gmail_url': self._gmail(item.get('to', ''), item.get('subject', ''), item.get('body', '')),
                'warning': ("Unreviewed broker address. Verify it on the company website and add it yourself before automatic sending."
                            if fdb.pending_review(state, item) else
                            "La demande est clôturée ; vérifiez avant d'envoyer." if request.get('state') in ('done', 'no_record') else ''),
            })
        requests = [item for item in items if item['label'] == 'request']
        followups = [item for item in items if item['label'] != 'request']
        host = ''
        try:
            host = fdb.smtp_host(profile) if profile else ''
        except (KeyError, TypeError):
            host = ''
        return {
            'items': items,
            'counts': {'total': len(items), 'requests': len(requests), 'followups': len(followups)},
            'smtp': {
                'host': host,
                'known': bool(host),
                'from': profile.get('email', ''),
                'port': _smtp_port(),
                'help': fdb.SMTP_HELP,
                'offline': self.offline,
            },
            'page_available': (self._outbox() / 'send.html').is_file(),
        }

    def send_smtp(self, data):
        if self.offline:
            raise UiError("Offline mode forbids SMTP sending.", 'offline', 403)
        limit = _int(data.get('limit'), 20, 1, 50)
        password = str(data.get('password') or '')
        state = self.store.read()
        profile = state.get('profile')
        if not profile:
            raise UiError("Set up your profile first.", 'profile_required', 409)
        try:
            host = fdb.smtp_host(profile)
        except (KeyError, TypeError):
            host = ''
        if not host:
            raise UiError(fdb.SMTP_HELP, 'smtp_host_unknown', 400)
        if not password and not os.environ.get('FDB_SMTP_PASS'):
            raise UiError("Enter an app password for this session. It will not be stored.", 'smtp_password_required', 400)
        invalid = [item for item in self._unsent(state) if not _valid_email(item.get('to', ''))]
        if invalid:
            raise UiError("One or more letters have no valid recipient. Fix the queue before sending.", 'invalid_recipient', 409)

        def action(current):
            before = {item['ref'] + ':' + item['label'] for item in self._unsent(current)}
            error = None
            done = []
            try:
                done = fdb.send_all(current, limit, password or None)
            except (fdb.Oops, OSError, smtplib.SMTPException) as problem:
                if isinstance(problem, smtplib.SMTPException):
                    error = fdb.explain(problem)
                else:
                    error = str(problem)
            after = {item['ref'] + ':' + item['label'] for item in self._unsent(current)}
            sent_ids = sorted(before - after)
            self._refresh_pages(current)
            return {
                'ok': not error,
                'done': done,
                'sent': sent_ids,
                'remaining': len(after),
                'error': error,
                'partial': bool(error and sent_ids),
                'password_used': bool(password or os.environ.get('FDB_SMTP_PASS')),
            }

        return self.store.mutate(action)

    # ---------------------------------------------------------------- forms

    def forms_view(self):
        state = self.store.read()
        profile = state.get('profile') or {}
        items = []
        for ref, request in state.get('requests', {}).items():
            if not _form_waiting(request):
                continue
            broker = state.get('brokers', {}).get(request.get('broker')) or {}
            fields = [{'label': 'Nom complet', 'value': profile.get('name', '')},
                      {'label': 'E-mail', 'value': profile.get('email', '')}]
            if profile.get('email2'):
                fields.append({'label': 'Autre e-mail', 'value': profile.get('email2', '')})
            where = self._where(profile)
            if where:
                fields.append({'label': 'Ville / région / pays', 'value': where})
            items.append({
                'ref': ref,
                'broker': broker.get('name') or request.get('broker') or 'Courtier inconnu',
                'broker_key': request.get('broker'),
                'form_url': fdb.form_url(broker),
                'state': request.get('state', ''),
                'state_label': STATE_LABELS.get(_display_state(request), 'État inconnu'),
                'subject': request.get('subject', ''),
                'body': request.get('body', ''),
                'copy_fields': fields,
                'can_noid': True,
                'can_mark_sent': True,
            })
        return {
            'items': items,
            'counts': {'waiting': len(items)},
            'profile': self._profile_public(profile) if profile else None,
            'privacy': PRIVACY,
            'page_available': (self._outbox() / 'forms.html').is_file(),
            'note': "Vous remplissez le formulaire, vous faites le CAPTCHA et vous cliquez vous-même. L'outil ne contourne rien et ne reçoit aucun document.",
        }

    def forms_generate(self, data):
        limit = _int(data.get('limit'), 10, 1, 100)

        def action(state):
            made = fdb.prepare_forms(state, limit)
            self._refresh_pages(state)
            return len(made)

        written = self.store.mutate(action)
        result = self.forms_view()
        result['written'] = written
        return result

    # ---------------------------------------------------------------- replies

    def replies_context(self):
        state = self.store.read()
        requests = []
        for ref, request in state.get('requests', {}).items():
            if request.get('state') == 'draft':
                continue
            broker = state.get('brokers', {}).get(request.get('broker')) or {}
            requests.append({
                'ref': ref,
                'broker': broker.get('name') or request.get('broker') or 'Courtier inconnu',
                'state': request.get('state', ''),
                'state_label': STATE_LABELS.get(request.get('state'), 'État inconnu'),
                'state_tone': STATE_TONES.get(request.get('state'), 'neutral'),
                'subject': request.get('subject', ''),
                'due_date': _date(request.get('due_at')),
                'can_reply': request.get('state') not in ('id_wall',),
            })
        kinds = []
        for key, label in KIND_LABELS.items():
            kinds.append({'key': key, 'label': label, 'meaning': KIND_MEANINGS.get(key, '')})
        return {
            'requests': requests,
            'kinds': kinds,
            'notice_days': fdb.NOTICE_DAYS,
            'silence_days': fdb.SILENCE_DAYS,
            'learned_count': len(state.get('learned', [])),
            'shipped_count': len(fdb.LEARNED),
        }

    def classify_reply(self, data):
        state = self.store.read()
        text = _body(data.get('text'))
        if not text:
            raise UiError("Paste the broker reply first.", 'reply_empty', 400)
        ref = _text(data.get('ref'), 40) or fdb.find_ref(state, text)
        request = state.get('requests', {}).get(ref) if ref else None
        if ref and not request:
            raise UiError("No request with reference %s." % ref, 'request_not_found', 404)
        kind = fdb.classify(fdb.request_reply_words(state, request, text) if request else text, state.get('learned', ()))
        can_apply = bool(request and request.get('state') != 'draft')
        blocked = ''
        if not ref:
            blocked = "Reference not found: specify it or include the request subject."
        elif not request:
            blocked = "Request not found."
        elif request.get('state') == 'draft':
            blocked = "The letter has not been sent yet."
        return {
            'ref': ref,
            'kind': kind,
            'kind_label': KIND_LABELS.get(kind, kind),
            'meaning_fr': KIND_MEANINGS.get(kind, ''),
            'meaning_en': fdb.MEANING.get(kind, ''),
            'can_apply': can_apply,
            'blocked_reason': blocked,
        }

    def apply_reply(self, data):
        text = _body(data.get('text'))
        if not text:
            raise UiError("Paste the broker reply first.", 'reply_empty', 400)
        ref = _text(data.get('ref'), 40)

        def action(state):
            result = fdb.read_reply(state, ref, text)
            self._refresh_pages(state)
            return result

        result = self.store.mutate(action)
        state = self.store.read()
        request = state.get('requests', {}).get(result.get('ref')) or {}
        broker = state.get('brokers', {}).get(request.get('broker')) or {}
        answer = result.get('answer')
        if answer:
            answer = dict(answer)
            answer['mailto'] = self._mailto(answer.get('to', ''), answer.get('subject', ''), answer.get('body', ''))
            answer['gmail_url'] = self._gmail(answer.get('to', ''), answer.get('subject', ''), answer.get('body', ''))
            answer['draft_available'] = bool(answer.get('draft') and Path(answer['draft']).is_file())
            answer['label_text'] = MAIL_LABELS.get(answer.get('kind', ''), answer.get('kind', ''))
            answer.pop('draft', None)
        result['answer'] = answer
        result['kind_label'] = KIND_LABELS.get(result.get('kind'), result.get('kind', ''))
        result['meaning_fr'] = KIND_MEANINGS.get(result.get('kind'), '')
        result['meaning_en'] = fdb.MEANING.get(result.get('kind'), '')
        result['request'] = self._request_public(state, result.get('ref'), request, detail=True) if request else None
        result['broker_email'] = broker.get('email', '')
        result['notice_due'] = request.get('notice_due') or 0
        result['notice_date'] = _date(request.get('notice_due'))
        regulator = result['request'].get('regulator') if result.get('request') else None
        result['regulator'] = regulator
        result['warnings'] = []
        if answer and (state.get('mail') and any(item.get('ref') == result.get('ref') for item in state.get('mail', []))):
            result['warnings'].append("La réponse est dans la file d'envoi ; l'état answered ne signifie pas qu'elle a été envoyée.")
        if answer and answer.get('kind') == 'final_notice':
            result['warnings'].append("L'échéance de 7 jours court à partir de la rédaction de la mise en demeure, pas de son envoi.")
        return result

    def teach(self, data):
        kind = _text(data.get('kind'), 40)
        phrase = _text(data.get('phrase'), 200)
        def action(state):
            return fdb.teach(state, kind, phrase)
        result = self.store.mutate(action)
        state = self.store.read()
        result['learned'] = self._learned_view(state)
        return result

    def _learned_view(self, state):
        state_rules = []
        for kind, phrase in state.get('learned', []):
            state_rules.append({'kind': kind, 'kind_label': KIND_LABELS.get(kind, kind), 'phrase': phrase})
        shipped = []
        for kind, phrase in fdb.LEARNED:
            shipped.append({'kind': kind, 'kind_label': KIND_LABELS.get(kind, kind), 'phrase': phrase})
        return {
            'state_rules': state_rules,
            'shipped_rules': shipped,
            'share': fdb.share(state),
            'counts': {'state': len(state_rules), 'shipped': len(shipped)},
        }

    def learned(self):
        return self._learned_view(self.store.read())

    # ---------------------------------------------------------------- IMAP inbox

    def inbox_view(self):
        state = self.store.read()
        profile = state.get('profile') or {}
        host = ''
        if profile:
            try:
                host = fdb.imap_host(profile)
            except (KeyError, TypeError, fdb.Oops):
                host = ''
        return {
            'imap': {
                'host': host,
                'known': bool(host),
                'from': profile.get('email', ''),
                'user': self._mail_user(profile),
            },
            'offline': self.offline,
            'read_count': len(state.get('read', [])),
            'note': "La boîte est ouverte en lecture seule. Les messages ne sont ni déplacés ni supprimés ; l'interface retient seulement les identifiants déjà lus.",
        }

    def inbox(self, data):
        if self.offline:
            raise UiError("Offline mode forbids IMAP reading.", 'offline', 403)
        state = self.store.read()
        profile = state.get('profile')
        if not profile:
            raise UiError("Set up your profile first.", 'profile_required', 409)
        try:
            host = fdb.imap_host(profile)
        except (KeyError, TypeError, fdb.Oops) as problem:
            raise UiError("Unknown IMAP provider. Enter the IMAP server address in the startup settings.", 'imap_host_unknown', 400, str(problem))
        password = str(data.get('password') or '')
        if not password and not os.environ.get('FDB_SMTP_PASS'):
            raise UiError("Enter this mailbox's app password. It will not be stored.", 'imap_password_required', 400)

        def action(current):
            messages = fdb.inbox(current, password or None)
            self._refresh_pages(current)
            return messages

        messages = self.store.mutate(action)
        state = self.store.read()
        rows = []
        for item in messages:
            row = dict(item)
            kind = row.get('kind', 'unclear')
            row['kind_label'] = KIND_LABELS.get(kind, kind)
            row['meaning_fr'] = KIND_MEANINGS.get(kind, row.get('meaning', ''))
            row['meaning_en'] = fdb.MEANING.get(kind, row.get('meaning', ''))
            answer = row.get('answer')
            if answer:
                answer = dict(answer)
                answer['mailto'] = self._mailto(answer.get('to', ''), answer.get('subject', ''), answer.get('body', ''))
                answer['gmail_url'] = self._gmail(answer.get('to', ''), answer.get('subject', ''), answer.get('body', ''))
                answer['draft_available'] = bool(answer.get('draft') and Path(answer['draft']).is_file())
                answer['label_text'] = MAIL_LABELS.get(answer.get('kind', ''), answer.get('kind', ''))
                answer.pop('draft', None)
            row['answer'] = answer
            ref = row.get('ref')
            request = state.get('requests', {}).get(ref) or {}
            row['request'] = self._request_public(state, ref, request, detail=True) if request else None
            row['form_url'] = row.pop('form', '') or ''
            if kind == 'stranger':
                row['warning'] = "Cette réponse ne vient pas du domaine du courtier. Elle n'a pas été appliquée automatiquement."
            else:
                row['warning'] = ''
            rows.append(row)
        return {
            'messages': rows,
            'counts': {
                'messages': len(rows),
                'answers': sum(1 for row in rows if row.get('answer')),
                'strangers': sum(1 for row in rows if row.get('kind') == 'stranger'),
            },
            'imap': {
                'host': host,
                'known': True,
                'from': profile.get('email', ''),
                'user': self._mail_user(profile),
            },
            'read_count': len(state.get('read', [])),
        }

    # ---------------------------------------------------------------- chase / routine

    @contextlib.contextmanager
    def _without_emailless_due(self, state):
        saved = []
        for request in state.get('requests', {}).values():
            if request.get('state') in ('sent', 'acknowledged', 'answered') and request.get('due_at'):
                broker = state.get('brokers', {}).get(request.get('broker')) or {}
                if not broker.get('email'):
                    saved.append((request, request['due_at']))
                    request['due_at'] = 0
        try:
            yield len(saved)
        finally:
            for request, due in saved:
                request['due_at'] = due

    def _run_chase(self, state):
        with self._without_emailless_due(state) as suppressed:
            result = fdb.chase(state)
        return result, suppressed

    def chase(self):
        def action(state):
            result, suppressed = self._run_chase(state)
            self._refresh_pages(state)
            return result, suppressed

        result, suppressed = self.store.mutate(action)
        state = self.store.read()
        reminders = []
        for item in result.get('reminders', []):
            row = dict(item)
            row['mailto'] = self._mailto(item.get('to', ''), item.get('subject', ''), item.get('body', ''))
            row['gmail_url'] = self._gmail(item.get('to', ''), item.get('subject', ''), item.get('body', ''))
            row.pop('draft', None)
            reminders.append(row)
        complaints = []
        seen = set()
        for item in result.get('complaints', []):
            row = dict(item)
            row['why_fr'] = WHY_LABELS.get(item.get('why', ''), item.get('why', ''))
            row['regulator_label'] = REGULATOR_LABELS.get(self._law_for_ref(state, item.get('ref')), item.get('regulator', ''))
            row['links'] = _links(item.get('how', ''))
            complaints.append(row)
            seen.add(item.get('ref'))
        brokers = state.get('brokers', {})
        requests = list(state.get('requests', {}).values())
        for item in self._form_silence_complaints(state, brokers, requests, fdb.now()):
            if item.get('ref') in seen:
                continue
            row = dict(item)
            row['why_fr'] = WHY_LABELS.get(item.get('why', ''), item.get('why', ''))
            row['regulator_label'] = REGULATOR_LABELS.get(self._law_for_ref(state, item.get('ref')), item.get('regulator', ''))
            row['links'] = _links(item.get('how', ''))
            complaints.append(row)
            seen.add(item.get('ref'))
        return {
            'reminders': reminders,
            'complaints': complaints,
            'counts': {'reminders': len(reminders), 'complaints': len(complaints)},
            'suppressed_no_email': suppressed,
            'note': "Les demandes sans adresse e-mail ne peuvent pas recevoir de relance ; vérifiez leur page de formulaire et la procédure de plainte.",
        }

    def _law_for_ref(self, state, ref):
        request = state.get('requests', {}).get(ref) or {}
        return request.get('law', '')

    def routine(self, data):
        limit = _int(data.get('limit'), 20, 1, 100)

        def action(state):
            fdb.need_profile(state)
            done = {
                'new_brokers': 0,
                'letters_written': 0,
                'forms_waiting': 0,
                'reminders_written': 0,
                'complaints_ready': 0,
                'sent': [],
                'notes': [],
                'suppressed_no_email': 0,
                'waiting_to_send': 0,
            }
            if self.offline:
                try:
                    counts = self._import_bundled(state)
                    done['new_brokers'] = counts.get('new', 0)
                    done['notes'].append("Offline mode: the bundled list was used.")
                except Exception as problem:
                    done['notes'].append("Could not import the bundled list: %s" % str(problem)[:160])
            else:
                try:
                    done['new_brokers'] = fdb.load_brokers(state).get('new', 0)
                except Exception as problem:
                    done['notes'].append("Could not refresh the list: %s" % (str(problem) or type(problem).__name__)[:160])
            done['letters_written'] = len(fdb.prepare(state, limit))
            fdb.prepare_forms(state, limit)
            done['forms_waiting'] = sum(1 for request in state.get('requests', {}).values() if _form_waiting(request))
            chased, suppressed = self._run_chase(state)
            done['reminders_written'] = len(chased.get('reminders', []))
            done['complaints_ready'] = len(chased.get('complaints', []))
            done['suppressed_no_email'] = suppressed
            done['waiting_to_send'] = len(self._unsent(state))
            self._refresh_pages(state)
            return done

        return self.store.mutate(action)

    # ---------------------------------------------------------------- export

    def export_state(self):
        state = self.store.read()
        return json.dumps(state, indent=1, ensure_ascii=False)
