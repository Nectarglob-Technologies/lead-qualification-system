"""Create a strong secret and write it into backend\\.env.

Run with:  scripts\\generate_secret.ps1                          JWT_SECRET_KEY (login tokens)
           scripts\\generate_secret.ps1 --name EMAIL_LINK_SECRET  signs the links in emails
           scripts\\generate_secret.ps1 --force                  replace an existing value

Only fills a value that is empty or missing, unless --force. Replacing JWT_SECRET_KEY logs
everyone out; replacing EMAIL_LINK_SECRET breaks the links in emails already sent.

The key is written to .env only; it is never printed.
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / "backend" / ".env"
KEY_NAME = "JWT_SECRET_KEY"
_KEY_LINE = re.compile(rf"^\s*{KEY_NAME}\s*=(.*)$")


def new_secret() -> str:
    return secrets.token_urlsafe(48)  # 64 URL-safe characters, 384 bits of randomness


NAMES = ("JWT_SECRET_KEY", "EMAIL_LINK_SECRET")


def update_env_text(
    text: str, secret: str, force: bool = False, key: str = KEY_NAME
) -> tuple[str, str]:
    """Return (new_text, outcome). outcome is 'added', 'replaced', 'filled' or 'kept'."""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    key_line = _KEY_LINE if key == KEY_NAME else re.compile(rf"^\s*{key}\s*=(.*)$")
    for i, line in enumerate(lines):
        match = key_line.match(line)
        if match:
            existing = match.group(1).strip().strip('"').strip("'")
            if existing and not force:
                return text, "kept"
            lines[i] = f"{key}={secret}"
            outcome = "replaced" if existing else "filled"
            return newline.join(lines) + newline, outcome
    body = newline.join(lines)
    if body and not body.endswith(newline):
        body += newline
    return f"{body}{key}={secret}{newline}", "added"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="generate_secret", description=__doc__)
    parser.add_argument("--force", action="store_true", help="replace an existing value")
    parser.add_argument("--name", choices=NAMES, default=KEY_NAME, help="which secret")
    args = parser.parse_args(argv)

    if not ENV_FILE.exists():
        print("[FAIL] backend\\.env not found. Run scripts\\setup.ps1 first (it creates it).")
        return 1

    text = ENV_FILE.read_text(encoding="utf-8")
    new_text, outcome = update_env_text(text, new_secret(), force=args.force, key=args.name)
    if outcome == "kept":
        print(f"[ OK ] {args.name} is already set in backend\\.env (left unchanged).")
        if args.name == KEY_NAME:
            print("       Use --force to replace it (this logs everybody out).")
        else:
            print("       Use --force to replace it (links in emails already sent stop working).")
        return 0
    ENV_FILE.write_text(new_text, encoding="utf-8", newline="")
    print(f"[ OK ] {args.name} {outcome} in {ENV_FILE} (64 random characters; not shown).")
    if outcome == "replaced" and args.name == KEY_NAME:
        print("       Existing login tokens are no longer valid: everyone must log in again.")
    if outcome == "replaced" and args.name != KEY_NAME:
        print("       Links in emails already sent (clicks, unsubscribe) no longer work.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
