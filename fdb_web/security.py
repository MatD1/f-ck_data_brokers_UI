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


def install_security(app):
    cfg = app.config['FDB_CONFIG']
    logger = logging.getLogger('fdb_web')

    @app.before_request
    def check_access():
        host = str(request.host or '').lower()
        if host not in cfg.allowed_hosts:
            return _error(421, 'bad_host', 'Host not allowed.')
        path = request.path
        if path.startswith('/api/') and path != '/api/health':
            token = str(request.headers.get('X-FDB-Token') or '')
            if (not token or not token.isascii() or not cfg.token.isascii()
                    or not secrets.compare_digest(token, cfg.token)):
                return _error(401, 'unauthorized', "Invalid access token.")
        if request.method not in ('GET', 'HEAD'):
            origin = str(request.headers.get('Origin') or '')
            if origin and origin not in cfg.allowed_origins:
                return _error(403, 'forbidden_origin', 'Origin not allowed.')
            if cfg.read_only and path not in READ_ONLY_POSTS:
                return _error(403, 'read_only', "The interface is read-only.")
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
            return _error(problem.status, problem.code, 'An internal error occurred.')
        return _error(problem.status, problem.code, problem.message, problem.detail, problem.field)

    @app.errorhandler(fdb.Oops)
    def cli_error(problem):
        raw = str(problem)
        code, status = _oops_status(raw)
        return _error(status, code, service.oops_message(raw), raw)

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(problem):
        return _error(413, 'payload_too_large', 'Request body too large.')

    @app.errorhandler(HTTPException)
    def http_error(problem):
        code = problem.name.lower().replace(' ', '_')
        return _error(problem.code or 500, code, problem.description or 'HTTP error.')

    @app.errorhandler(Exception)
    def unexpected(problem):
        # Exception strings and tracebacks may contain email addresses or credentials.
        logger.error('Unhandled request error: %s', type(problem).__name__)
        return _error(500, 'internal_error', 'An internal error occurred.')
