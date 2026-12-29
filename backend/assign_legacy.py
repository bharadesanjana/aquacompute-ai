from argparse import ArgumentParser

from .auth import AuthRepository, normalize_email
from .database import local_repository


def main():
    parser = ArgumentParser(description="Assign a legacy application to a registered account (local operator only).")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("list", help="List legacy applications with no owner.")
    assign = subcommands.add_parser("assign", help="Assign exactly one verified application to its owner.")
    assign.add_argument("--application-id", type=int, required=True)
    assign.add_argument("--email", required=True)
    args = parser.parse_args()
    repo = local_repository()
    repo.initialize()
    if args.command == "list":
        for item in repo.unowned_applications():
            print(item["id"], item["name"])
        return
    try:
        email = normalize_email(args.email)
    except ValueError as error:
        parser.error(str(error))
    user = AuthRepository(repo).get_user(email)
    if user is None:
        parser.error("No registered account has that email.")
    if not repo.assign_legacy_application(args.application_id, user["id"]):
        parser.error("That application is missing or already has an owner.")
    print(f"Assigned legacy application {args.application_id} to registered account {user['id']}.")


if __name__ == "__main__":
    main()
