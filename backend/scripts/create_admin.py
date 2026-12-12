"""Create the admin account - the one that owns the rows from before the sellers.

    cd backend
    .venv/Scripts/python scripts/create_admin.py --email admin@company.com --password "..."

The password can also come from MARBLE_ADMIN_PASSWORD (the safer way: a
password on the command line is visible in the process list), or be typed with
--prompt. The email can come from MARBLE_ADMIN_EMAIL.

Both can live in the repository's `.env.local` file (`KEY=VALUE` lines), which
the app reads when it starts; the shell wins over the file.

The script also gives the admin the rows that existed before the sellers did:
the products, the tiles and the history the shop made become the admin's, and
nobody else sees them. It is idempotent - running it again with the same
email does nothing unless --force is given (which resets the password).
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from sqlmodel import select  # noqa: E402

from app import auth, models, storage  # noqa: E402
from app.models import User  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--email", help="the admin's email address (or MARBLE_ADMIN_EMAIL)")
    ap.add_argument("--password",
                    help="the admin's password (visible in the process list: prefer the "
                         "environment variable)")
    ap.add_argument("--prompt", action="store_true",
                    help="type the password instead of giving it here")
    ap.add_argument("--name", default="Admin", help="the name shown in the app")
    ap.add_argument("--shop", default="", help="the shop's name")
    ap.add_argument("--force", action="store_true",
                    help="reset the password of an account that already exists")
    args = ap.parse_args()

    email = (args.email or os.environ.get("MARBLE_ADMIN_EMAIL", "")).strip().lower()
    if not email:
        print("give the email address with --email, or in MARBLE_ADMIN_EMAIL")
        return 2
    if "@" not in email or "." not in email.split("@")[-1]:
        print("that is not an email address")
        return 2
    password = args.password or os.environ.get("MARBLE_ADMIN_PASSWORD", "")
    if not password and args.prompt:
        if not sys.stdin.isatty():
            print("there is no terminal to type the password in")
            return 2
        password = getpass.getpass("the admin's password: ")
    if not password:
        print("give the password with --password, with MARBLE_ADMIN_PASSWORD, or with --prompt")
        return 2
    problem = auth.password_problem(password)
    if problem:
        print(problem)
        return 2

    eng = models.engine()
    with models.session() as s:
        user = s.exec(select(User).where(User.email == email)).first()
        if user is not None and not args.force:
            print(f"there is already an account for {email} (a {user.role}). "
                  "Use --force to reset its password.")
            return 1
        if user is None:
            user = User(id=storage.new_id(), email=email,
                        password_hash=auth.hash_password(password), role="admin",
                        display_name=args.name, shop_name=args.shop, is_active=True)
            s.add(user)
            action = "created"
        else:
            user.password_hash = auth.hash_password(password)
            user.role = "admin"
            user.is_active = True
            if args.name:
                user.display_name = args.name
            if args.shop:
                user.shop_name = args.shop
            s.add(user)
            action = "updated"
        s.commit()
        s.refresh(user)
        admin_id = user.id

    # the admin owns the rows that existed before the sellers did
    models.set_setting(eng, "admin_owner_id", admin_id)
    moved = models.assign_legacy_owner(eng, admin_id)

    print(f"{action} the admin {email} (id {admin_id})")
    print(f"{moved} row(s) without an owner now belong to the admin")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
