"""Authentication use cases.

Every function here takes an explicit ``Session`` and commits its own unit of
work, so the same logic is reusable from HTTP routes, the CLI and tests.
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AuthenticationError, ConflictError
from app.core.security import (
    WWW_AUTHENTICATE,
    create_access_token,
    hash_password,
    verify_password,
)
from app.models.audit_log import AuditAction, AuditEntityType
from app.models.user import User, UserRole
from app.schemas.token import Token
from app.services import audit_service


def normalize_email(email: str) -> str:
    """Store and compare emails in one canonical form.

    Without this, ``Alice@example.com`` and ``alice@example.com`` would be two
    accounts and the unique index would not protect us.
    """

    return email.strip().lower()


def get_user_by_email(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(User.email == normalize_email(email)))


def register_user(session: Session, email: str, password: str) -> User:
    """Create a regular user. Role cannot be chosen by the client."""

    email = normalize_email(email)
    user = User(
        email=email,
        password_hash=hash_password(password),
        role=UserRole.USER,
    )
    session.add(user)
    try:
        # Flush before staging the audit row: a duplicate email must be rejected
        # by the unique index *before* anything is written claiming success.
        session.flush()
    except IntegrityError as exc:
        # Two concurrent registrations can both pass a prior existence check;
        # the unique index is the real guard, so translate its error too.
        session.rollback()
        raise ConflictError(
            "Email is already registered", details={"field": "email"}
        ) from exc

    audit_service.record(
        session,
        action=AuditAction.USER_REGISTERED,
        entity_type=AuditEntityType.USER,
        entity_id=user.id,
        actor_user_id=user.id,
        details={"email": user.email},
    )
    session.commit()
    session.refresh(user)
    return user


def authenticate_user(session: Session, email: str, password: str) -> User:
    """Return the user for valid credentials, otherwise raise 401.

    Unknown email and wrong password share one message so the endpoint cannot
    be used to enumerate registered accounts.
    """

    user = get_user_by_email(session, email)
    if user is None or not verify_password(password, user.password_hash):
        raise AuthenticationError(
            "Incorrect email or password", headers=WWW_AUTHENTICATE
        )

    # Successful logins are part of the trail. Failed attempts are deliberately
    # not written: otherwise a password-guessing script could fill the table with
    # rows it controls, and each row would leak whether the email exists.
    audit_service.record(
        session,
        action=AuditAction.USER_LOGGED_IN,
        entity_type=AuditEntityType.USER,
        entity_id=user.id,
        actor_user_id=user.id,
        details={"email": user.email},
    )
    session.commit()
    return user


def issue_token(user: User) -> Token:
    """Mint an access token for an already authenticated user."""

    token, expires_in = create_access_token(user.id)
    return Token(access_token=token, expires_in=expires_in)


def ensure_admin(
    session: Session, email: str, password: str | None = None
) -> tuple[User, str]:
    """Create an admin, or promote/reset an existing account.

    Returns ``(user, description)`` where description summarises what changed.
    This is the only path to the ``admin`` role: no API can grant it, so a
    compromised regular account cannot escalate itself.
    """

    email = normalize_email(email)
    user = get_user_by_email(session, email)

    if user is None:
        if not password:
            raise ValueError("A password is required when creating a new admin")
        user = User(
            email=email,
            password_hash=hash_password(password),
            role=UserRole.ADMIN,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        return user, "created"

    changes: list[str] = []
    if user.role != UserRole.ADMIN:
        user.role = UserRole.ADMIN
        changes.append("role promoted to admin")
    if password:
        user.password_hash = hash_password(password)
        changes.append("password reset")

    if changes:
        session.commit()
        session.refresh(user)

    return user, "; ".join(changes) if changes else "unchanged"
