"""Operational CLI.

Usage::

    python -m app.cli create-admin --email admin@example.com
    python -m app.cli create-admin --email admin@example.com --password '...'

The admin role can only be granted here. No HTTP endpoint accepts a role, so
privilege escalation through the API is impossible by construction.
"""

import argparse
import getpass
import sys

from app.db.session import SessionLocal
from app.services import auth_service

MIN_PASSWORD_LENGTH = 8


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli", description="FastAPI Task Manager 运维命令"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_admin = subparsers.add_parser(
        "create-admin", help="创建管理员；已存在则提升角色"
    )
    create_admin.add_argument("--email", required=True, help="管理员邮箱")
    create_admin.add_argument(
        "--password",
        help="密码；不传则交互输入（推荐，避免密码留在 shell 历史里）",
    )
    return parser


def create_admin(email: str, password: str | None) -> int:
    """Create or promote an admin and print the outcome."""

    if password is None:
        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat password: "):
            print("两次输入的密码不一致", file=sys.stderr)
            return 1

    if len(password) < MIN_PASSWORD_LENGTH:
        print(f"密码至少需要 {MIN_PASSWORD_LENGTH} 个字符", file=sys.stderr)
        return 1

    with SessionLocal() as session:
        user, outcome = auth_service.ensure_admin(session, email, password)

    print(f"{user.email} (role={user.role.value}) -> {outcome}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "create-admin":
        return create_admin(args.email, args.password)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
