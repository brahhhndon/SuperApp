#!/usr/bin/env python3
"""One-time Google authorization, run on a machine that has a browser.

The Unraid container can't open a consent screen, so this does it here and
leaves behind a token the container can refresh forever.

    1. In Google Cloud, create an OAuth client of type *Desktop app* in a
       project with the Google Calendar API enabled, and download its JSON.
    2. python3 scripts/authorize.py ~/Downloads/client_secret_xxx.json
    3. Copy the token it writes to the server's data directory:
       scp data/token.json <server>:<appdata-path>/date-night-tracker/data/

Re-running is safe: it overwrites the token with a fresh one.
"""

import argparse
import os
import sys

# Allow running as `python3 scripts/authorize.py` from the repo root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.config import settings  # noqa: E402
from app.services.google_calendar import SCOPES  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "client_secret",
        help="Path to the Desktop OAuth client JSON downloaded from Google Cloud",
    )
    parser.add_argument(
        "--out",
        default=settings.token_path,
        help="Where to write the token (default: {})".format(settings.token_path),
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Local port for the loopback redirect (default: pick a free one)",
    )
    args = parser.parse_args()

    if not os.path.exists(args.client_secret):
        print("No such file: {}".format(args.client_secret), file=sys.stderr)
        return 1

    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print(
            "google-auth-oauthlib isn't installed.\n"
            "    pip install -r requirements.txt",
            file=sys.stderr,
        )
        return 1

    flow = InstalledAppFlow.from_client_secrets_file(args.client_secret, SCOPES)
    # access_type=offline + prompt=consent is what actually gets you a refresh
    # token. Without it the container is locked out again in an hour.
    credentials = flow.run_local_server(
        port=args.port,
        access_type="offline",
        prompt="consent",
        open_browser=True,
    )

    if not credentials.refresh_token:
        print(
            "Google returned no refresh token. Revoke the app's access at\n"
            "  https://myaccount.google.com/permissions\n"
            "and run this again.",
            file=sys.stderr,
        )
        return 1

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.out, "w") as fh:
        fh.write(credentials.to_json())
    os.chmod(args.out, 0o600)

    print("Wrote {}".format(args.out))
    print("Scopes: {}".format(", ".join(credentials.scopes or SCOPES)))
    print(
        "\nNext: copy it to the server's data directory, e.g.\n"
        "  scp {} <server>:<appdata-path>/date-night-tracker/data/token.json".format(args.out)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
