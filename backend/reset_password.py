from argparse import ArgumentParser
from getpass import getpass

from .auth import hash_password, normalize_email
from .database import local_repository


def main():
    parser = ArgumentParser(description="Reset an existing local account password without changing its application data.")
    parser.add_argument("--email", required=True)
    args = parser.parse_args()
    try:
        email = normalize_email(args.email)
    except ValueError as error:
        parser.error(str(error))
    repo = local_repository()
    if not repo.path.is_file():
        parser.error("Configured SQLite database does not exist.")
    with repo.transaction() as db:
        user = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if user is None:
        parser.error("No registered account has that email in the configured database.")
    print(f"Database: {repo.path.resolve()} | Account ID: {user['id']}")
    password = getpass("New password (12–128 characters): ")
    if not 12 <= len(password) <= 128 or not password.strip():
        parser.error("Choose a password between 12 and 128 characters.")
    if password != getpass("Confirm new password: "):
        parser.error("Passwords do not match.")
    password_hash = hash_password(password)
    with repo.transaction() as db:
        updated = db.execute("UPDATE users SET password_hash = ? WHERE id = ? AND email = ?",
                             (password_hash, user["id"], email)).rowcount
        if updated != 1:
            parser.error("Account no longer exists.")
        db.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
    print("Password changed. Old sessions were revoked. Your application records were preserved.")


if __name__ == "__main__":
    main()
