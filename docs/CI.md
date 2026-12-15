# Security CI

This fork deploys natively with Python and systemd. The inherited Docker publishing workflow has been replaced in-place (the legacy filename is retained to prevent the old publisher running alongside CI). It does not publish images or deploy to production.

On every push, pull request, manual run and weekly schedule on the default branch, CI installs the runtime dependencies in a fresh Python 3.12 environment, runs preflight and the full test suite including the repository privacy scanner, checks dependency consistency, and audits the installed runtime dependencies with pip-audit from a separate virtual environment. The audit fails on known vulnerabilities or errors; it is not a guarantee of security.

Actions are pinned to full commit SHAs, checkout does not persist credentials, and the workflow receives read-only contents permission. No SMTP or UI tokens are required. Dependabot proposes dependency updates; review them and require passing checks before merging.

## Local verification

```bash
python -m pip install --upgrade -r requirements.txt
python -m pip check
python scripts/preflight.py --skip-docker
python -m unittest -v
python -m pip install pip-audit==2.10.1
python -m pip_audit --strict -r requirements.txt
```

Before any production deployment: require green CI, back up the private state directory, record the deployed commit, install dependencies in a separate virtual environment, and preserve offline mode until live-mail testing is complete. Keep the reverse proxy private, use HTTPS and do not expose the backend port to the Internet.

The startup log no longer contains the access token. Run the existing print-token command explicitly as the service account to obtain the private access URL. Never paste that URL into logs, issues or public messages.
