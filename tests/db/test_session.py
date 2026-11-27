import pytest
from sqlalchemy import text

from app.db.session import engine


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
