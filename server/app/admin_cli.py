"""Grant and revoke platform admins (plan 0023 AC6, ADR-0046).

This command is the only way to do it: there is no API or UI.

    python -m app.admin_cli grant <email> [--yes]
    python -m app.admin_cli revoke <email> [--yes] [--force]
    python -m app.admin_cli list

It acts on whatever ``DATABASE_URL`` resolves to (the repo ``.env`` points at
production), so every run prints the target ``host/dbname`` first, and a write
asks for the database name to be typed back unless ``--yes`` is given. Exit
status: 0 done (or already so), 1 refused.
"""
from __future__ import annotations

import argparse
import sys
from typing import Callable, List, Optional

from sqlalchemy.engine import make_url

from app import deps
from app.adapters.persistence import repositories as repo
from app.adapters.persistence.db import normalize_database_url

ACTOR_LABEL = "cli"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.admin_cli",
                                     description="Manage platform admins.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("grant", "make an existing user a platform admin"),
                       ("revoke", "remove a user's platform admin access")):
        command = commands.add_parser(name, help=text)
        command.add_argument("email")
        command.add_argument("--yes", action="store_true",
                             help="do not ask to type the database name")
        if name == "revoke":
            command.add_argument("--force", action="store_true",
                                 help="allow removing the last platform admin")
    commands.add_parser("list", help="list the platform admins")
    return parser


def _refuse(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def _is_last_admin(users: repo.SqlUserRepo, user_id, *,
                   for_update: bool = False) -> bool:
    admins = users.list_platform_admins(for_update=for_update)
    return [a.id for a in admins] == [user_id]


_LAST_ADMIN = ("refused: this is the last platform admin; pass --force to "
               "remove them anyway")


def main(argv: Optional[List[str]] = None,
         ask: Callable[[str], str] = input) -> int:
    args = _parser().parse_args(argv)
    url = make_url(normalize_database_url(deps.get_settings().database_url))
    print(f"Target database: {url.host}/{url.database}")
    factory = deps.get_session_factory()

    if args.command == "list":
        with factory() as session, session.begin():
            admins = repo.SqlUserRepo(session).list_platform_admins()
        for user in admins:
            print(f"{user.email}  ({user.name or '-'}, {user.status})")
        print(f"{len(admins)} platform admin(s)")
        return 0

    grant = args.command == "grant"
    with factory() as session, session.begin():
        users = repo.SqlUserRepo(session)
        user = users.get_by_email(args.email)
        # a grant needs a real sign-in: an invited row may be a mistyped email
        if user is None or (grant and user.google_sub is None):
            return _refuse("user not found — sign in once first")
        if user.is_platform_admin == grant:
            print(f"{user.email} is {'already' if grant else 'not'} a platform "
                  f"admin; nothing changed")
            return 0
        if not grant and not args.force and _is_last_admin(users, user.id):
            return _refuse(_LAST_ADMIN)

    # no transaction is held while the operator reads the prompt
    if not args.yes:
        print(f"About to {args.command} platform admin: {user.email}")
        try:
            typed = ask("type the db name to confirm: ")
        except (EOFError, KeyboardInterrupt):
            typed = ""
        if typed.strip() != url.database:
            return _refuse("not confirmed; nothing changed")

    with factory() as session, session.begin():
        users = repo.SqlUserRepo(session)
        if not grant and not args.force and _is_last_admin(
                users, user.id, for_update=True):
            return _refuse(_LAST_ADMIN)
        current = users.get(user.id)
        if current is None or current.is_platform_admin == grant:
            return _refuse("the user changed meanwhile; nothing changed")
        users.set_platform_admin(user.id, grant)
        repo.SqlPlatformAuditRepo(session).record(
            actor_user_id=None, actor_label=ACTOR_LABEL,
            action="admin.grant" if grant else "admin.revoke",
            target_type="user", target_id=user.id,
            before={"is_platform_admin": not grant},
            after={"is_platform_admin": grant})
    print(f"{'granted' if grant else 'revoked'}: {user.email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
