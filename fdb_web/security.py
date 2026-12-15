"""Token, Host/Origin, CSP and JSON errors for the local Flask UI."""
import logging
import secrets

import fuck_data_brokers as fdb
from flask import jsonify, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

import fdb_ui_service as service

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
       "object-src 'none'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")

READ_ONLY_POSTS = {'/api/replies/classify', '/api/requests/preview'}


def _error(status, code, message, detail=None, field=None):
    return jsonify({'error': {'code': code, 'message': message, 'detail': detail, 'field': field}}), status


def _oops_status(message):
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
    if ('Use your full legal name' in message or 'look like an email' in message
            or 'Where you live must be' in message):
        return 'profile_invalid', 400
    if 'That reply is empty' in message:
        return 'reply_empty', 400
    if 'cannot tell which request' in message:
        return 'reply_unresolved', 400
    return 'oops', 400


def _oops_message(message):
    replacements = {
        'Tell me who you are first': "Renseignez d'abord votre profil (nom, e-mail, juridiction).",
        'Use your full legal name, first and last': 'Indiquez votre nom légal complet, prénom et nom.',
        'That does not look like an email address': "Cette adresse e-mail n'est pas valide.",
        'The other email has to be different from the first one': 'La seconde adresse e-mail doit être différente de la première.',
        'Where you live must be one of': 'Choisissez une juridiction dans la liste.',
        'A broker needs a name and a privacy email address': "Un courtier a besoin d'un nom et d'une adresse e-mail de confidentialité.",
        'That reply is empty': 'La réponse est vide. Collez ce que le courtier a écrit.',
        'cannot tell which request': "Je n'arrive pas à identifier la demande. Précisez la référence req-….",
        'No request with reference': "Aucune demande ne correspond à cette référence.",
        'That letter has not been sent yet': "Cette lettre n'a pas encore été envoyée.",
        'not waiting on a form': "Cette demande n'attend pas de formulaire.",
        'No privacy law backs this request': "Aucune loi ne soutient cette demande : il n'y a pas d'autorité à saisir.",
        'Your email provider refused that password': "Votre fournisseur a refusé le mot de passe. Utilisez un mot de passe d'application, pas votre mot de passe normal.",
    }
    for prefix, replacement in replacements.items():
        if prefix in message:
            return replacement
    return message


def install_security(app):
    cfg = app.config['FDB_CONFIG']
    logger = logging.getLogger('fdb_web')

    @app.before_request
    def check_access():
        host = str(request.host or '').lower()
        if host not in cfg.allowed_hosts:
            return _error(421, 'bad_host', 'Hôte non autorisé.')
        path = request.path
        if path.startswith('/api/') and path != '/api/health':
            token = str(request.headers.get('X-FDB-Token') or '')
            if (not token or not token.isascii() or not cfg.token.isascii()
                    or not secrets.compare_digest(token, cfg.token)):
                return _error(401, 'unauthorized', "Jeton d'accès invalide. Utilisez l'URL affichée dans le terminal.")
        if request.method not in ('GET', 'HEAD'):
            origin = str(request.headers.get('Origin') or '')
            if origin and origin not in cfg.allowed_origins:
                return _error(403, 'forbidden_origin', 'Origine non autorisée.')
            if cfg.read_only and path not in READ_ONLY_POSTS:
                return _error(403, 'read_only', "L'interface est en lecture seule.")
        return None

    @app.after_request
    def add_headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cross-Origin-Opener-Policy'] = 'same-origin'
        response.headers['Cross-Origin-Resource-Policy'] = 'same-origin'
        response.headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=()'
        response.headers['Content-Security-Policy'] = CSP
        if request.path.startswith('/api/'):
            logger.info('%s %s', request.method, request.path)
        return response

    @app.errorhandler(service.UiError)
    def ui_error(problem):
        if problem.status >= 500:
            logger.error('Service error: %s', problem.code)
            return _error(problem.status, problem.code, 'Une erreur interne est survenue.')
        return _error(problem.status, problem.code, problem.message, problem.detail, problem.field)

    @app.errorhandler(fdb.Oops)
    def cli_error(problem):
        raw = str(problem)
        code, status = _oops_status(raw)
        return _error(status, code, _oops_message(raw), raw)

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(problem):
        return _error(413, 'payload_too_large', 'Corps de requête trop volumineux.')

    @app.errorhandler(HTTPException)
    def http_error(problem):
        code = problem.name.lower().replace(' ', '_')
        return _error(problem.code or 500, code, problem.description or 'Erreur HTTP.')

    @app.errorhandler(Exception)
    def unexpected(problem):
        # Exception strings and tracebacks may contain email addresses or credentials.
        logger.error('Unhandled request error: %s', type(problem).__name__)
        return _error(500, 'internal_error', 'Une erreur interne est survenue.')
