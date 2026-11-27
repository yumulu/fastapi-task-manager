import pytest
from sqlalchemy import text

from app.db import session as session_module
from app.db.session import engine, get_db


class _SpySession:
    """Stand-in for ``Session`` that only records whether it was closed.

    A real session cannot prove this: SQLAlchemy sessions are reusable after
    ``close()``, so there is no attribute to assert on. The spy makes the
    "the connection always goes back to the pool" contract observable.
    """

    def __init__(self) -> None:
        self.closed = False

    def __enter__(self) -> "_SpySession":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.closed = True


@pytest.mark.skipif(
    engine.url.get_backend_name() != "sqlite",
    reason="This PRAGMA is specific to SQLite.",
)
def test_sqlite_foreign_keys_are_enabled() -> None:
    with engine.connect() as connection:
        foreign_keys_enabled = connection.execute(
            text("PRAGMA foreign_keys")
        ).scalar_one()

    assert foreign_keys_enabled == 1


def test_get_db_closes_the_session_after_the_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = _SpySession()
    monkeypatch.setattr(session_module, "SessionLocal", lambda: spy)

    generator = get_db()
    assert next(generator) is spy
    with pytest.raises(StopIteration):
        next(generator)

    assert spy.closed


def test_get_db_closes_the_session_when_the_request_is_abandoned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A client disconnect closes the dependency generator early; the session
    # must still be released instead of leaking until GC runs.
    spy = _SpySession()
    monkeypatch.setattr(session_module, "SessionLocal", lambda: spy)

    generator = get_db()
    next(generator)
    generator.close()

    assert spy.closed
