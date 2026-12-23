import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Account, AccountKind, Base
from app.db.seed import seed_defaults
from app.services.vault import vault


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()
    seed_defaults(session)
    yield session
    session.close()


@pytest.fixture()
def checking_account(db):
    account = Account(name="UniCredit Checking", kind=AccountKind.checking, currency="EUR")
    db.add(account)
    db.commit()
    return account


@pytest.fixture(autouse=True)
def isolated_vault(tmp_path, monkeypatch):
    """Tests never see (or touch) the vault of the installation they run in."""
    monkeypatch.setattr(vault, "data_dir", tmp_path)
    monkeypatch.setattr("app.services.crypto._KEY_FILE", tmp_path / ".fernet.key")
    monkeypatch.setattr(vault, "_secrets", None)
    monkeypatch.setattr(vault, "_sessions", {})


@pytest.fixture()
def client(db):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    def _override():
        yield db

    app.dependency_overrides[get_db] = _override
    yield TestClient(app, base_url="http://localhost")
    app.dependency_overrides.clear()
