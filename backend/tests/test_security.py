import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api import guard
from app.config import settings
from app.db import session
from app.db.init import init_db
from app.db.models import Account, AccountKind
from app.services import crypto
from app.services import vault as vault_module
from app.services.vault import vault

PASSWORD = "correct horse battery"
CSV = {"file": ("x.csv", b"date,amount,description\n2026-12-01,-5.00,injected\n")}


# --- other websites -------------------------------------------------------------


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://localhost:9999"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_other_websites_cannot_write(client, checking_account, headers):
    data = {"account_id": str(checking_account.id), "preset": "generic"}
    assert client.post("/api/import/commit", headers=headers, data=data, files=CSV).status_code == 403
    assert client.post("/api/connections/sync-all", headers=headers).status_code == 403
    assert client.post("/api/auth/setup", headers=headers, json={"password": PASSWORD}).status_code == 403
    assert client.get("/api/transactions").json()["total"] == 0


@pytest.mark.parametrize("origin", [settings.frontend_origin, "http://localhost", None])
def test_the_app_itself_can_write(client, checking_account, origin):
    data = {"account_id": str(checking_account.id), "preset": "generic"}
    headers = {"Origin": origin} if origin else {}
    assert client.post("/api/import/commit", headers=headers, data=data, files=CSV).status_code == 200


def test_docker_setup_can_write(client, monkeypatch):
    # nginx forwards the host without its port; FRONTEND_ORIGIN is set in docker-compose.yml
    monkeypatch.setattr(settings, "frontend_origin", "http://localhost:8080")
    headers = {"Host": "localhost", "Origin": "http://localhost:8080"}
    assert client.post("/api/connections/sync-all", headers=headers).status_code == 200


def test_unknown_host_names_are_refused(client):
    for host in ("evil.example", "localhost.evil.example", ""):
        assert client.get("/api/accounts", headers={"Host": host}).status_code == 400
    for host in ("localhost:5173", "127.0.0.1:3000", "[::1]:5173"):
        assert client.get("/api/accounts", headers={"Host": host}).status_code == 200


# --- password protection --------------------------------------------------------


@pytest.fixture()
def installation(tmp_path, monkeypatch):
    """A real on-disk installation with made-up data and keys."""
    monkeypatch.setattr(vault_module, "SCRYPT", {"n": 2**10, "r": 8, "p": 1})
    monkeypatch.setattr(crypto, "_KEY_FILE", tmp_path / ".fernet.key")
    monkeypatch.setattr(settings, "fernet_key", None)
    monkeypatch.setattr(settings, "enable_banking_private_key_path", str(tmp_path / "bank.pem"))
    (tmp_path / "bank.pem").write_text("MADE-UP BANK KEY")

    plain = create_engine(
        f"sqlite:///{tmp_path / 'finance.db'}", connect_args={"check_same_thread": False}
    )
    monkeypatch.setattr(session, "engine", plain)
    monkeypatch.setattr(session, "SessionLocal", sessionmaker(bind=plain, expire_on_commit=False))
    monkeypatch.setattr("app.db.session.SessionLocal", session.SessionLocal)
    with plain.connect() as connection:
        connection.execute(text("PRAGMA journal_mode=WAL"))
    init_db()
    with session.SessionLocal() as db:
        db.add(Account(name="VERYPRIVATE", kind=AccountKind.checking))
        db.commit()
    yield tmp_path
    session.engine.dispose()


@pytest.fixture()
def app_client(installation):
    from app.main import app

    return TestClient(app, base_url="http://localhost")


def restart(client):
    """What a backend restart does: keys and sessions leave memory."""
    session.engine.dispose()
    vault._secrets = None
    vault.end_sessions()


def test_setup_encrypts_everything_and_removes_the_originals(app_client, installation):
    encrypted = crypto.encrypt_dict({"session_id": "abc"})

    response = app_client.post("/api/auth/setup", json={"password": PASSWORD})

    assert response.json() == {"leftovers": []}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    names = {p.name for p in installation.iterdir()}
    assert names - {"finance.enc.db-wal", "finance.enc.db-shm"} == {"vault.json", "finance.enc.db"}
    everything = b"".join(p.read_bytes() for p in installation.iterdir())
    for secret in (b"VERYPRIVATE", b"MADE-UP BANK KEY", b"SQLite format 3", PASSWORD.encode()):
        assert secret not in everything
    assert [a["name"] for a in app_client.get("/api/accounts").json()] == ["VERYPRIVATE"]
    assert crypto.decrypt_dict(encrypted) == {"session_id": "abc"}
    assert vault.secret("enable_banking_key") == "MADE-UP BANK KEY"


def test_locked_after_restart_until_the_right_password(app_client):
    app_client.post("/api/auth/setup", json={"password": PASSWORD})
    restart(app_client)

    assert app_client.get("/api/auth/status").json() == {"protected": True, "unlocked": False}
    assert app_client.get("/api/accounts").status_code == 401
    assert app_client.get("/api/enablebanking/callback").status_code == 401
    assert app_client.post("/api/auth/unlock", json={"password": "wrong"}).status_code == 403
    assert app_client.get("/api/accounts").status_code == 401

    assert app_client.post("/api/auth/unlock", json={"password": PASSWORD}).status_code == 200
    assert app_client.get("/api/accounts").status_code == 200


def test_lock_and_idle_timeout_end_the_session(app_client, monkeypatch):
    app_client.post("/api/auth/setup", json={"password": PASSWORD})
    stolen = dict(app_client.cookies)
    app_client.post("/api/auth/lock")
    assert app_client.get("/api/accounts", cookies=stolen).status_code == 401

    app_client.post("/api/auth/unlock", json={"password": PASSWORD})
    monkeypatch.setattr(vault_module, "IDLE_SECONDS", -1)
    assert app_client.get("/api/accounts").status_code == 401


def test_every_api_route_is_locked(app_client):
    from app.main import app

    app_client.post("/api/auth/setup", json={"password": PASSWORD})
    app_client.cookies.clear()
    paths = app.openapi()["paths"]
    assert len(paths) > 20
    for path, methods in paths.items():
        if path in guard.OPEN_PATHS | guard.CALLBACK_PATHS:
            continue
        for method in methods:
            assert app_client.request(method, path).status_code == 401, (method, path)


def test_bank_redirect_works_without_the_cookie_but_needs_its_state(app_client):
    app_client.post("/api/auth/setup", json={"password": PASSWORD})
    app_client.cookies.clear()
    response = app_client.get(
        "/api/enablebanking/callback?code=x&state=guess", headers={"Sec-Fetch-Site": "cross-site"}
    )
    assert response.status_code == 404  # reached the route; no connection has this state


def test_failed_encryption_changes_nothing(app_client, installation, monkeypatch):
    def fail(plain, target, key):
        target.write_bytes(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(vault_module, "_encrypt_copy", fail)
    assert app_client.post("/api/auth/setup", json={"password": PASSWORD}).status_code == 409
    assert {"finance.db", "bank.pem"} <= {p.name for p in installation.iterdir()}
    assert not {"vault.json", "finance.enc.db", "finance.enc.partial"} & {
        p.name for p in installation.iterdir()
    }
    assert len(app_client.get("/api/accounts").json()) == 1


def test_password_rules(app_client):
    assert app_client.post("/api/auth/setup", json={"password": "short"}).status_code == 422
    app_client.post("/api/auth/setup", json={"password": PASSWORD})
    again = app_client.post("/api/auth/setup", json={"password": "another password"})
    assert again.status_code == 409


def test_real_password_settings_are_slow_to_guess():
    assert vault_module.SCRYPT == {"n": 2**17, "r": 8, "p": 1}
