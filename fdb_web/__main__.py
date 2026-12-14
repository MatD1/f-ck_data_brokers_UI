"""Run the local Flask UI with Waitress on 0.0.0.0:8080."""
import argparse
import os
import sys
import urllib.parse

from waitress import serve

import fuck_data_brokers as fdb
from .app import create_app
from .config import WebConfig, env_int


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='fdb_web',
        description="Interface web locale pour f*ck_data_brokers.",
    )
    parser.add_argument('--host', default='127.0.0.1', help='bind address (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8080, help='port (defaut : 8080)')
    parser.add_argument('--public-url', default=os.environ.get('FDB_UI_PUBLIC_URL') or '',
                        help='URL affichee et autorisee (defaut : http://127.0.0.1:8080/)')
    parser.add_argument('--home', default='', help='dossier FDB_HOME (defaut : ~/.fuck_data_brokers)')
    parser.add_argument('--offline', action='store_true', help='liste livrée uniquement, sans registre ni SMTP/IMAP')
    parser.add_argument('--read-only', action='store_true', help='consultation seule')
    parser.add_argument('--no-scheduler', action='store_true', help='désactiver la routine planifiée')
    parser.add_argument('--log-file', default=os.environ.get('FDB_UI_LOG') or '', help='journal opérationnel persistant')
    parser.add_argument('--auto-interval', type=int, default=env_int('FDB_UI_AUTO_INTERVAL', 0),
                        help='intervalle de la routine auto en secondes (0 = désactivée)')
    parser.add_argument('--auto-limit', type=int, default=env_int('FDB_UI_AUTO_LIMIT', 20, 1, 100),
                        help='lettres par routine planifiée')
    parser.add_argument('--auto-initial-delay', type=int, default=env_int('FDB_UI_AUTO_INITIAL_DELAY', 60),
                        help='délai avant la première routine')
    parser.add_argument('--smtp-host', default='', help='serveur SMTP par defaut (les reglages enregistres dans l UI restent prioritaires)')
    parser.add_argument('--smtp-port', type=int, default=0, help='port SMTP par defaut (priorite aux reglages de l UI)')
    parser.add_argument('--smtp-user', default='', help='utilisateur SMTP par defaut (priorite aux reglages de l UI)')
    parser.add_argument('--imap-host', default='', help='serveur IMAP par defaut (priorite aux reglages de l UI)')
    parser.add_argument('--token-file', default=os.environ.get('FDB_UI_TOKEN_FILE') or '',
                        help='fichier du jeton persistant (defaut : $FDB_HOME/ui_token)')
    parser.add_argument('--print-token', action='store_true',
                        help='afficher seulement l URL d acces et quitter')
    parser.add_argument('--version', action='store_true', help='afficher les versions')
    args = parser.parse_args(argv)

    if args.version:
        print('fdb_web %s / fuck_data_brokers %s' % (__import__('fdb_ui_service').UI_VERSION, fdb.VERSION))
        return 0
    if not 0 <= args.port <= 65535:
        print('Le port doit être compris entre 0 et 65535.')
        return 2
    if args.home:
        home = os.path.abspath(os.path.expanduser(args.home))
        if os.path.exists(home) and not os.path.isdir(home):
            print("--home doit pointer vers un dossier.")
            return 2
        os.environ['FDB_HOME'] = home
    if args.smtp_host:
        os.environ['FDB_SMTP_HOST'] = args.smtp_host
    if args.smtp_port:
        os.environ['FDB_SMTP_PORT'] = str(args.smtp_port)
    if args.smtp_user:
        os.environ['FDB_SMTP_USER'] = args.smtp_user
    if args.imap_host:
        os.environ['FDB_IMAP_HOST'] = args.imap_host
    if hasattr(os, 'umask'):
        os.umask(0o077)

    cfg = WebConfig(
        host=args.host, port=args.port, public_url=args.public_url,
        offline=args.offline, read_only=args.read_only, log_file=args.log_file,
        token_file=args.token_file,
        auto_interval=args.auto_interval, auto_limit=args.auto_limit,
        auto_initial_delay=args.auto_initial_delay,
        allow_scheduler=not args.no_scheduler,
    )
    public = cfg.public_url.rstrip('/')
    url = public + '/#t=' + urllib.parse.quote(cfg.token)
    if args.print_token:
        print(url)
        return 0
    app = create_app(cfg, start_scheduler=False)
    print()
    print('  f*ck_data_brokers — interface web locale')
    print('  État      : %s' % (cfg.state_home / 'state.json'))
    print('  Écoute    : %s/' % public)
    print('  Accès     : use --print-token to retrieve the private access URL')
    print('  Jeton     : %s' % (('persistant (%s)' % cfg.token_detail) if cfg.token_persistent
                               else cfg.token_detail))
    if cfg.offline:
        print('  Mode      : hors ligne')
    if cfg.read_only:
        print('  Mode      : lecture seule')
    if cfg.scheduler_enabled:
        print('  Routine   : toutes les %d secondes (max %d lettres, sans envoi)' % (cfg.auto_interval, cfg.auto_limit))
    if cfg.log_file:
        print('  Logs      : %s' % cfg.log_file)
    print()

    scheduler = app.extensions.get('fdb_scheduler')
    if scheduler:
        scheduler.start()
    try:
        serve(app, host=args.host, port=args.port, threads=8, ident='fdb-web')
    except OSError as problem:
        print("Impossible d'ouvrir %s:%s : %s" % (args.host, args.port, problem))
        return 1
    except KeyboardInterrupt:
        print('\nArrêt.')
    finally:
        if scheduler:
            scheduler.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
