#!/usr/bin/env python
"""Read-only import of a real Trackier network into Sentinel.

    # 1) put the network's Global API Key in .env (never commit it):   TRACKIER_API_KEY=...
    #    and whitelist this machine's IP in the Trackier panel: Automation -> API
    .venv/bin/python scripts/trackier_sync.py --check                              # connectivity only
    .venv/bin/python scripts/trackier_sync.py --days 7 --admin-email you@company.com # import + create login

The admin password is read from SENTINEL_TRACKIER_ADMIN_PASSWORD or prompted (never passed on the command line).
Only GET requests to an allow-list of Trackier reporting endpoints are made; nothing is written to Trackier.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.database.session import SessionLocal, init_db  # noqa: E402
from app.integrations.trackier.client import TrackierAPIError, TrackierClient  # noqa: E402
from app.integrations.trackier.importer import ensure_tenant, import_network  # noqa: E402


def main() -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--network", default=s.trackier_network, help="Trackier panel host, e.g. demo.trackier.io (label only; the key selects the network)")
    ap.add_argument("--days", type=int, default=s.trackier_sync_days)
    ap.add_argument("--check", action="store_true", help="only verify the key / IP whitelist with one read call")
    ap.add_argument("--admin-email", help="create a Sentinel admin login for this tenant")
    args = ap.parse_args()
    if not s.trackier_api_key:
        print("TRACKIER_API_KEY is not set. Add it to .env (Trackier panel -> Automation -> API -> Global API Key).")
        return 2
    client = TrackierClient(s.trackier_api_key, s.trackier_api_base)
    try:
        if args.check:
            data = client.get("/v2/advertisers", {"limit": 1})
            print(f"OK: key accepted for {args.network}; advertisers endpoint returned {len(data.get('advertisers') or [])} row(s).")
            return 0
        init_db()
        password = None
        if args.admin_email:
            password = os.environ.get("SENTINEL_TRACKIER_ADMIN_PASSWORD") or getpass.getpass(f"Password for {args.admin_email}: ")
            if len(password) < 10:
                print("Password must be at least 10 characters.")
                return 2
        db = SessionLocal()
        try:
            tenant = ensure_tenant(db, args.network, args.admin_email, password)
            result = import_network(db, client, tenant.id, args.network, days=args.days)
        finally:
            db.close()
        print(f"Imported {args.network} into tenant '{tenant.slug}' (window {result['window'][0]} -> {result['window'][1]} UTC)")
        for k, v in sorted(result["counts"].items()):
            print(f"  {k:32s} {v:>10,}")
        for w in result["warnings"]:
            print(f"  WARNING: {w}")
        print(f"  Trackier API requests made: {result['api_requests']}")
        return 0
    except TrackierAPIError as exc:
        print(f"Trackier API error: {exc}")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
