"""JSON API for the local UI."""
from flask import Blueprint, Response, current_app, jsonify, request

import fdb_ui_service as service

bp = Blueprint('api', __name__, url_prefix='/api')


def svc():
    return current_app.extensions['fdb_service']


def payload():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def confirm(data, code, message):
    if data.get('confirm') is not True:
        raise service.UiError(message, code, 400)


@bp.get('/health')
def health():
    return jsonify(svc().health())


@bp.get('/meta')
def meta():
    data = svc().meta()
    scheduler = current_app.extensions.get('fdb_scheduler')
    data['scheduler'] = scheduler.info() if scheduler else {'enabled': False}
    return jsonify(data)


@bp.get('/scheduler')
def scheduler_info():
    scheduler = current_app.extensions.get('fdb_scheduler')
    return jsonify(scheduler.info() if scheduler else {'enabled': False})


@bp.get('/settings/mail')
def mail_settings():
    return jsonify(svc().mail_view())


@bp.put('/settings/mail')
def save_mail_settings():
    return jsonify(svc().save_mail_settings(payload()))


@bp.get('/dashboard')
def dashboard():
    return jsonify(svc().dashboard())


@bp.get('/profile')
def profile():
    return jsonify(svc().profile_view())


@bp.put('/profile')
def save_profile():
    return jsonify(svc().save_profile(payload()))


@bp.get('/brokers')
def brokers():
    return jsonify(svc().list_brokers(request.args.to_dict(flat=True)))


@bp.post('/brokers')
def add_broker():
    return jsonify(svc().add_broker(payload())), 201


@bp.post('/brokers/import')
def import_brokers():
    return jsonify(svc().import_brokers(payload()))


@bp.post('/brokers/skip')
def skip_brokers():
    data = payload()
    confirm(data, 'skip_not_confirmed', "Confirm excluding the brokers.")
    return jsonify(svc().skip_brokers(data))


@bp.get('/platforms')
def platforms():
    return jsonify(svc().platforms(request.args.to_dict(flat=True)))


@bp.post('/requests/preview')
def preview_requests():
    return jsonify(svc().preview_generate(payload()))


@bp.get('/requests')
def requests_list():
    return jsonify(svc().list_requests(request.args.to_dict(flat=True)))


@bp.get('/requests/<ref>')
def request_detail(ref):
    return jsonify(svc().get_request(ref))


@bp.put('/requests/<ref>/draft')
def edit_draft(ref):
    return jsonify(svc().edit_draft(ref, payload()))


@bp.post('/requests/generate')
def generate_requests():
    return jsonify(svc().generate(payload()))


@bp.post('/requests/mark-sent')
def mark_sent():
    data = payload()
    if data.get('all'):
        confirm(data, 'mark_all_not_confirmed', 'Confirm marking all letters as sent.')
    return jsonify(svc().mark_sent(data))


@bp.post('/requests/<ref>/noid')
def noid(ref):
    confirm(payload(), 'noid_not_confirmed', "Confirm refusing to send an identity document.")
    return jsonify(svc().noid(ref))


@bp.get('/send')
def send_view():
    return jsonify(svc().send_view())


@bp.post('/send/authorise')
def authorise_draft():
    data = payload()
    confirm(data, 'review_required', 'Confirm this recipient for the selected draft.')
    return jsonify(svc().authorise_draft(data))


@bp.post('/send/smtp')
def send_smtp():
    data = payload()
    confirm(data, 'send_not_confirmed', "Confirm sending the letters.")
    return jsonify(svc().send_smtp(data))


@bp.get('/forms')
def forms_view():
    return jsonify(svc().forms_view())


@bp.post('/forms/generate')
def forms_generate():
    return jsonify(svc().forms_generate(payload()))


@bp.get('/replies/context')
def replies_context():
    return jsonify(svc().replies_context())


@bp.post('/replies/classify')
def classify_reply():
    return jsonify(svc().classify_reply(payload()))


@bp.post('/replies')
def apply_reply():
    return jsonify(svc().apply_reply(payload()))


@bp.post('/teach')
def teach():
    return jsonify(svc().teach(payload()))


@bp.get('/learned')
def learned():
    return jsonify(svc().learned())


@bp.get('/inbox')
def inbox_context():
    return jsonify(svc().inbox_view())


@bp.post('/inbox')
def inbox_read():
    data = payload()
    confirm(data, 'inbox_not_confirmed', 'Confirm reading your mailbox.')
    return jsonify(svc().inbox(data))


@bp.put('/mail/<ref>/<label>')
def edit_mail(ref, label):
    return jsonify(svc().edit_mail(ref, label, payload()))


@bp.post('/mail/remove')
def remove_mail():
    data = payload()
    confirm(data, 'mail_remove_not_confirmed', 'Confirm removing this follow-up.')
    return jsonify(svc().remove_mail(data.get('ref', ''), data.get('label', '')))


@bp.post('/chase')
def chase():
    return jsonify(svc().chase())


@bp.post('/routine')
def routine():
    return jsonify(svc().routine(payload()))


@bp.post('/state/backup')
def state_backup():
    return jsonify(svc().state_backup())


@bp.get('/state/export')
def state_export():
    data = svc().export_state().encode('utf-8')
    return Response(data, mimetype='application/json', headers={
        'Content-Disposition': 'attachment; filename="fdb-state.json"',
        'Cache-Control': 'no-store',
    })
