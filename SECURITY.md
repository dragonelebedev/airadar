# Security policy

AI RADAR processes personal data (number plates, images of people) and produces evidence for
administrative cases. Please treat security issues seriously.

## Reporting a vulnerability

Do **not** open a public issue. Use GitHub's
[private vulnerability reporting](../../security/advisories/new) for this repository.
We aim to acknowledge reports within 7 days.

## Deployment checklist

- Change the initial `admin` password and delete `INITIAL_ADMIN_PASSWORD.txt`.
- Keep the data directory (`AIRADAR_DATA`) private and backed up: it holds the HMAC signing and
  pseudonymisation keys under `keys/`, camera credentials and the evidence database.
- Never commit `data/`, `.env`, `*.pem` or `*.key` (already in `.gitignore`).
- Supply registry/OAuth secrets via environment variables or files, never in YAML.
- Replace the self-signed certificate with one from a trusted CA; do not expose port 8080 to the
  internet without a reverse proxy and TLS.
- Run go2rtc only on `127.0.0.1` (the default).
