"""Run the local Flask UI with Waitress on 0.0.0.0:8080."""
import argparse
import os
import sys
import urllib.parse

from waitress import serve

import fdb_ui_service as service
import fuck_data_brokers as fdb
from .app import create_app
from .config import DEFAULT_PORT, WebConfig, env_int


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='fdb_web',
        description="Local web interface for f*ck_data_brokers.",
    )
    parser.add_argument('--host', default='127.0.0.1', help='bind address (default: 127.0.0.1)')
    parser.add_argument('--port', type=int, help='port (default: 8080)')
    parser.add_argument('--public-url', default=os.environ.get('FDB_UI_PUBLIC_URL') or '',
                        help='public URL to display and allow (default: http://127.0.0.1:8080/)')
    parser.add_argument('--home', default='', help='FDB_HOME directory (default: ~/.fuck_data_brokers)')
    parser.add_argument('--offline', action='store_true', help='use the bundled list only and disable registry access, SMTP and IMAP')
    parser.add_argument('--read-only', action='store_true', help='allow read-only access')
    parser.add_argument('--no-scheduler', action='store_true', help='disable the scheduled routine')
    parser.add_argument('--log-file', default=os.environ.get('FDB_UI_LOG') or '', help='persistent operational log file')
    parser.add_argument('--auto-interval', type=int, default=env_int('FDB_UI_AUTO_INTERVAL', 0),
                        help='scheduled routine interval in seconds (0 disables it)')
    parser.add_argument('--auto-limit', type=int, default=env_int('FDB_UI_AUTO_LIMIT', 20, 1, 100),
                        help='letters per scheduled run')
    parser.add_argument('--auto-initial-delay', type=int, default=env_int('FDB_UI_AUTO_INITIAL_DELAY', 60),
                        help='delay in seconds before the first scheduled run')
    parser.add_argument('--smtp-host', default='', help='default SMTP server (saved UI settings take priority)')
    parser.add_argument('--smtp-port', type=int, default=0, help='default SMTP port (saved UI settings take priority)')
    parser.add_argument('--smtp-user', default='', help='default SMTP user (saved UI settings take priority)')
    parser.add_argument('--imap-host', default='', help='default IMAP server (saved UI settings take priority)')
    parser.add_argument('--token-file', default=os.environ.get('FDB_UI_TOKEN_FILE') or '',
                        help='persistent token file (default: $FDB_HOME/ui_token)')
    parser.add_argument('--print-token', action='store_true',
                        help='print the private access URL and exit (defaults to FDB_UI_PORT when set)')
    parser.add_argument('--version', action='store_true', help='show version information')
    args = parser.parse_args(argv)

    if args.version:
        print('fdb_web %s / fuck_data_brokers %s' % (service.UI_VERSION, fdb.VERSION))
        return 0
    if args.port is None:
        # Compose exec skips the entrypoint that normally exports the public URL.
        args.port = DEFAULT_PORT
        if args.print_token and not args.public_url:
            args.port = env_int('FDB_UI_PORT', DEFAULT_PORT, 1, 65535)
    if not 0 <= args.port <= 65535:
        print('Port must be between 0 and 65535.')
        return 2
    if args.home:
        home = os.path.abspath(os.path.expanduser(args.home))
        if os.path.exists(home) and not os.path.isdir(home):
            print("--home must point to a directory.")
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
    if args.print_token:
        print(public + '/#t=' + urllib.parse.quote(cfg.token))
        return 0
    app = create_app(cfg, start_scheduler=False)
    print()
    print('  f*ck_data_brokers — local web interface')
    print('  State     : %s' % (cfg.state_home / 'state.json'))
    print('  Origin    : %s' % service.startup_origin(public))
    if cfg.token_persistent:
        print('  Access    : run python -m fdb_web --print-token with the same configuration')
    else:
        print('  Access    : fix token file permissions or set FDB_UI_TOKEN and restart')
    print('  Token     : %s' % (('persistent (%s)' % cfg.token_detail) if cfg.token_persistent
                               else cfg.token_detail))
    if cfg.offline:
        print('  Mode      : offline')
    if cfg.read_only:
        print('  Mode      : read-only')
    if cfg.scheduler_enabled:
        print('  Routine   : every %d seconds (up to %d letters, no sending)' % (cfg.auto_interval, cfg.auto_limit))
    if cfg.log_file:
        print('  Logs      : %s' % cfg.log_file)
    print()

    scheduler = app.extensions.get('fdb_scheduler')
    if scheduler:
        scheduler.start()
    try:
        serve(app, host=args.host, port=args.port, threads=8, ident='fdb-web')
    except OSError as problem:
        print("Could not bind to %s:%s: %s" % (args.host, args.port, problem))
        return 1
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        if scheduler:
            scheduler.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
