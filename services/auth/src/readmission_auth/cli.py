"""``readmission-auth``: make a signing key and hash demo passwords.

    readmission-auth gen-key --out secrets/auth-signing-key.pem
    readmission-auth hash-password            # asks for the password, prints the Argon2id hash

Neither command sends anything anywhere. Keep the key file and passwords out of git.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from readmission_auth.keys import SigningKey, new_private_key_pem
from readmission_auth.settings import MIN_PASSWORD_LENGTH
from readmission_auth.tokens import hash_password


def gen_key(out: str) -> None:
    pem = new_private_key_pem()
    if out == "-":
        sys.stdout.write(pem.decode())
        return
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Created owner-read-only; refuse to overwrite an existing key by accident.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(pem)
    print(f"wrote {path} (key id {SigningKey.from_pem(pem).kid})", file=sys.stderr)


def read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Again: ") != password:
            raise SystemExit("the passwords don't match")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SystemExit(f"use at least {MIN_PASSWORD_LENGTH} characters")
    return password


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="readmission-auth", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    key = commands.add_parser("gen-key", help="write a new Ed25519 signing key (PEM)")
    key.add_argument("--out", required=True, help="file to create, or - for standard output")
    pw = commands.add_parser("hash-password", help="print the Argon2id hash of a password")
    pw.add_argument("--stdin", action="store_true", help="read the password from standard input")
    args = parser.parse_args(argv)

    if args.command == "gen-key":
        gen_key(args.out)
    else:
        print(hash_password(read_password(args.stdin)))


if __name__ == "__main__":
    main()
