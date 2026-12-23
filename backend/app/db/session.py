from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import DATA_DIR, settings

VAULT_FILE = DATA_DIR / "vault.json"


def _set_sqlite_pragma(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def encrypted_engine(path: Path, key: bytes) -> Engine:
    """Engine for a SQLCipher database; `key` is the raw 32-byte database key."""
    from sqlcipher3 import dbapi2 as sqlcipher

    def connect():
        connection = sqlcipher.connect(str(path), check_same_thread=False)
        connection.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
        return connection

    encrypted = create_engine(f"sqlite:///{path}", module=sqlcipher, creator=connect)
    event.listen(encrypted, "connect", _set_sqlite_pragma)
    return encrypted


engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)

if settings.database_url.startswith("sqlite"):
    event.listen(engine, "connect", _set_sqlite_pragma)

# While locked there is no database to talk to, so sessions stay unbound and fail
# loudly instead of silently creating a new unencrypted file.
SessionLocal = sessionmaker(
    bind=None if VAULT_FILE.exists() else engine, autoflush=False, expire_on_commit=False
)


def use_engine(new_engine: Engine) -> None:
    global engine
    old, engine = engine, new_engine
    SessionLocal.configure(bind=new_engine)
    old.dispose()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
