import runpy
import sys

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import cli
from app.core.security import verify_password
from app.models.user import User, UserRole
from app.services.auth_service import ensure_admin, get_user_by_email


def test_ensure_admin_creates_admin(db_session: Session) -> None:
    user, outcome = ensure_admin(db_session, "Admin@Example.com", "password123")

    assert outcome == "created"
    assert user.email == "admin@example.com"
    assert user.role == UserRole.ADMIN
    assert verify_password("password123", user.password_hash)


def test_ensure_admin_promotes_existing_user(
    db_session: Session, make_user
) -> None:
    make_user(email="boss@example.com", password="password123", role=UserRole.USER)

    user, outcome = ensure_admin(db_session, "boss@example.com")

    assert outcome == "role promoted to admin"
    assert user.role == UserRole.ADMIN
    # Promotion must not silently invalidate the existing password.
    assert verify_password("password123", user.password_hash)


def test_ensure_admin_requires_password_for_new_account(db_session: Session) -> None:
    with pytest.raises(ValueError):
        ensure_admin(db_session, "fresh@example.com")


def test_ensure_admin_does_not_duplicate_account(db_session: Session) -> None:
    ensure_admin(db_session, "admin@example.com", "password123")
    ensure_admin(db_session, "admin@example.com", "another-password")

    total = db_session.scalar(select(func.count()).select_from(User))
    assert total == 1


def test_ensure_admin_is_a_no_op_for_an_existing_admin(
    db_session: Session,
) -> None:
    created, _ = ensure_admin(db_session, "admin@example.com", "password123")
    original_hash = created.password_hash

    again, outcome = ensure_admin(db_session, "admin@example.com")

    # Re-running the command must be safe: no commit, no password reset.
    assert outcome == "unchanged"
    assert again.password_hash == original_hash


def test_cli_create_admin(monkeypatch, session_factory, capsys) -> None:
    monkeypatch.setattr(cli, "SessionLocal", session_factory)

    exit_code = cli.main(
        ["create-admin", "--email", "boss@example.com", "--password", "password123"]
    )

    assert exit_code == 0
    assert "role=admin" in capsys.readouterr().out


def test_cli_rejects_short_password(monkeypatch, session_factory, capsys) -> None:
    monkeypatch.setattr(cli, "SessionLocal", session_factory)

    exit_code = cli.main(
        ["create-admin", "--email", "boss@example.com", "--password", "short"]
    )

    assert exit_code == 1
    assert "至少" in capsys.readouterr().err
    with session_factory() as session:
        assert get_user_by_email(session, "boss@example.com") is None


def test_cli_prompts_for_password_when_the_flag_is_omitted(
    monkeypatch, session_factory, capsys
) -> None:
    answers = iter(["password123", "password123"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(cli, "SessionLocal", session_factory)

    exit_code = cli.main(["create-admin", "--email", "prompted@example.com"])

    assert exit_code == 0
    assert "role=admin" in capsys.readouterr().out


def test_cli_aborts_when_the_repeated_password_differs(
    monkeypatch, session_factory, capsys
) -> None:
    answers = iter(["password123", "password123-typo"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(cli, "SessionLocal", session_factory)

    exit_code = cli.main(["create-admin", "--email", "typo@example.com"])

    assert exit_code == 1
    assert "不一致" in capsys.readouterr().err
    # Nothing is written when the confirmation fails.
    with session_factory() as session:
        assert get_user_by_email(session, "typo@example.com") is None


def test_module_entrypoint_help_exits_zero(monkeypatch, capsys) -> None:
    # The README tells people to run ``python -m app.cli``; this keeps the
    # documented entrypoint honest instead of only testing ``main()`` directly.
    monkeypatch.setattr(sys, "argv", ["app.cli", "--help"])

    with pytest.raises(SystemExit) as exit_info:
        runpy.run_module("app.cli", run_name="__main__", alter_sys=True)

    assert exit_info.value.code == 0
    assert "create-admin" in capsys.readouterr().out
