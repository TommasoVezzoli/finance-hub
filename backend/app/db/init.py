from sqlalchemy import Engine, inspect, text
from sqlalchemy.schema import CreateColumn

from app.db import session
from app.db.models import Base
from app.db.seed import seed_defaults


def init_db() -> None:
    """Create missing tables, columns and built-in categories in the database now in use."""
    Base.metadata.create_all(session.engine)
    add_missing_columns(session.engine)
    with session.SessionLocal() as db:
        seed_defaults(db)


def add_missing_columns(engine: Engine) -> None:
    """Upgrade older databases in place. New columns must be nullable or have a
    server_default; anything beyond adding columns needs a real migration."""
    inspector = inspect(engine)
    with engine.begin() as connection:
        for table in Base.metadata.sorted_tables:
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name not in existing:
                    definition = CreateColumn(column).compile(engine)
                    connection.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN {definition}'))
