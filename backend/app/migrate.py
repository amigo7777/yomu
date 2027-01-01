"""Read-only schema readiness check shared by API, workers and import scripts."""
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from .db import engine


def migration_config() -> Config:
    return Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))


def require_schema_head(bind=engine) -> None:
    expected = set(ScriptDirectory.from_config(migration_config()).get_heads())
    with bind.connect() as connection:
        actual = set(MigrationContext.configure(connection).get_current_heads())
    if not expected or actual != expected:
        raise RuntimeError(
            f"Database schema is not at Alembic head (current={sorted(actual)}, "
            f"expected={sorted(expected)}). Run docker compose run --rm migrate "
            "before starting Yomu. Do not stamp head manually."
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check"])
    parser.parse_args()
    require_schema_head()
    print("Database schema is at Alembic head.")
