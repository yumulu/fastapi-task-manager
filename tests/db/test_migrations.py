import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CORE_TABLES = {"users", "tasks", "audit_logs"}


def run_alembic(database_url: str, *arguments: str) -> None:
    """Run Alembic in a fresh process against a temporary database."""

    environment = os.environ.copy()
    environment["DATABASE_URL"] = database_url
    environment["PYTHONPATH"] = str(PROJECT_ROOT)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(PROJECT_ROOT / "alembic.ini"),
            *arguments,
        ],
        cwd=PROJECT_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_migration_upgrade_and_downgrade(tmp_path: Path) -> None:
    database_url = f"sqlite:///{tmp_path.joinpath('migration.db').as_posix()}"
    run_alembic(database_url, "upgrade", "head")

    engine = create_engine(database_url)
    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    assert CORE_TABLES.issubset(table_names)

    users_checks = inspector.get_check_constraints("users")
    assert any(
        "user" in constraint["sqltext"] and "admin" in constraint["sqltext"]
        for constraint in users_checks
    )

    task_index_names = {
        index["name"] for index in inspector.get_indexes("tasks")
    }
    assert "ix_tasks_owner_deleted_created" in task_index_names

    task_foreign_keys = inspector.get_foreign_keys("tasks")
    assert any(
        foreign_key["referred_table"] == "users"
        for foreign_key in task_foreign_keys
    )

    engine.dispose()
    run_alembic(database_url, "downgrade", "base")

    engine = create_engine(database_url)
    remaining_tables = set(inspect(engine).get_table_names())
    engine.dispose()

    assert CORE_TABLES.isdisjoint(remaining_tables)
