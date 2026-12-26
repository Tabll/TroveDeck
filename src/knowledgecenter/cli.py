import argparse
import getpass

from sqlalchemy import select

from .auth import hash_password
from .db import transaction
from .models import Book, Library, TodoList, User
from .storage import current, library_key


def create_user(username, password):
    with transaction() as db:
        store = current(db, write=True)
        if db.scalar(select(User).where(User.username == username)):
            raise SystemExit("User already exists; nothing changed.")
        user = User(username=username, password_hash=hash_password(password), is_admin=True, legacy_access=True)
        db.add(user)
        db.flush()
        db.add(TodoList(owner_id=user.id, name="收集箱"))
        db.add(Book(owner_id=user.id, name="个人账本"))
        library = Library(owner_id=user.id, name="个人资料", directory=user.id)
        db.add(library)
        db.flush()
        store.put(library_key(library, ".kb-source-id"), library.source_id.encode(), immutable=True)
    return user.id


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sentry-test", help="Send one synthetic Sentry error without reading business data")
    user = sub.add_parser("create-user")
    user.add_argument("username")
    for name in ["init-vault", "rotate-vault", "retire-old-machines"]:
        child = sub.add_parser(name)
        child.add_argument("username")
        if name != "retire-old-machines":
            child.add_argument("--recovery-file", required=True)
    recovery = sub.add_parser("recover-machine")
    recovery.add_argument("--recovery-file", required=True)
    recovery.add_argument("--machine-file", required=True)
    recovered_vault = sub.add_parser("recover-vault")
    recovered_vault.add_argument("--recovery-file", required=True)
    args = parser.parse_args()
    if args.command == "sentry-test":
        from .error_reporting import smoke_test

        smoke_test()
    elif args.command == "create-user":
        create_user(args.username, getpass.getpass("Initial password (not logged): "))
        print("User and default resources created.")
    else:
        from .vault import initialize
        from .vault_ops import recover_vault, restore_machine, retire_machine_slots, rotate_vault_key

        with transaction(vault=True) as db:
            if args.command == "recover-machine":
                restore_machine(db, args.recovery_file, args.machine_file)
            elif args.command == "recover-vault":
                recover_vault(db, args.recovery_file)
            else:
                with transaction() as public_db:
                    user = public_db.scalar(select(User).where(User.username == args.username))
                if not user:
                    raise SystemExit("User not found.")
                if args.command == "init-vault":
                    initialize(db, user.id, args.recovery_file)
                elif args.command == "rotate-vault":
                    rotate_vault_key(db, user.id, args.recovery_file)
                else:
                    retire_machine_slots(db, user.id)
        print("Key operation completed; no secret material printed.")


if __name__ == "__main__":
    main()
