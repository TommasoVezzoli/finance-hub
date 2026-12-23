"""Password protection for everything the app stores.

A random key encrypts the database (SQLCipher). That key, the credentials key and the
Enable Banking private key are sealed in vault.json with a key derived from the
password (scrypt). The password itself is never stored, so it cannot be recovered.

Not covered: Trade Republic session cookies, which pytr writes to data/tr/ itself.
"""

import base64
import getpass
import json
import os
import secrets
import threading
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from app.config import BASE_DIR, DATA_DIR, settings
from app.db import session

SCRYPT = {"n": 2**17, "r": 8, "p": 1}
IDLE_SECONDS = 30 * 60


class VaultError(RuntimeError):
    """Protection could not be set up or opened."""


class WrongPasswordError(VaultError):
    pass


def _password_key(password: str, salt: bytes, params: dict) -> Fernet:
    raw = Scrypt(salt=salt, length=32, **params).derive(password.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


def _enable_banking_key_file() -> Path | None:
    if not settings.enable_banking_private_key_path:
        return None
    path = BASE_DIR / settings.enable_banking_private_key_path  # absolute paths win
    return path if path.exists() else None


class Vault:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self._secrets: dict[str, str] | None = None
        self._sessions: dict[str, float] = {}
        self._lock = threading.Lock()

    @property
    def file(self) -> Path:
        return self.data_dir / "vault.json"

    @property
    def database(self) -> Path:
        return self.data_dir / "finance.enc.db"

    @property
    def enabled(self) -> bool:
        return self.file.exists()

    @property
    def unlocked(self) -> bool:
        return self._secrets is not None

    def secret(self, name: str) -> str | None:
        return (self._secrets or {}).get(name)

    # --- sessions ---------------------------------------------------------------

    def new_session(self) -> str:
        token = secrets.token_urlsafe(32)
        self._sessions[token] = time.monotonic()
        return token

    def check_session(self, token: str | None) -> bool:
        """Valid while unlocked and used within the last 30 minutes."""
        last_used = self._sessions.get(token or "")
        if last_used is None or not self.unlocked:
            return False
        if time.monotonic() - last_used > IDLE_SECONDS:
            self._sessions.pop(token, None)
            return False
        self._sessions[token] = time.monotonic()
        return True

    def end_sessions(self) -> None:
        self._sessions.clear()

    # --- opening ----------------------------------------------------------------

    def unlock(self, password: str) -> bool:
        """Check the password. Returns True when this call opened the database."""
        with self._lock:
            if not self.enabled:
                raise VaultError("No password has been set yet")
            sealed = json.loads(self.file.read_text())
            key = _password_key(password, base64.b64decode(sealed["salt"]), sealed["scrypt"])
            try:
                opened = json.loads(key.decrypt(sealed["secrets"].encode()))
            except InvalidToken:
                raise WrongPasswordError("Wrong password")
            if self.unlocked:
                return False
            session.use_engine(
                session.encrypted_engine(self.database, bytes.fromhex(opened["database_key"]))
            )
            self._secrets = opened
            return True

    # --- first-time setup -------------------------------------------------------

    def create(self, password: str) -> list[str]:
        """Encrypt existing data. Returns readable files that could not be removed."""
        with self._lock:
            if self.enabled:
                raise VaultError("A password is already set")
            url = session.engine.url
            if url.get_backend_name() != "sqlite" or not url.database:
                raise VaultError("Password protection needs the default SQLite database")
            if self.database.exists():
                raise VaultError(f"{self.database.name} already exists; move it away first")

            plain = Path(url.database)
            fernet_file = self.data_dir / ".fernet.key"
            bank_key_file = _enable_banking_key_file()
            database_key = secrets.token_bytes(32)
            contents = {"database_key": database_key.hex()}
            if settings.fernet_key:
                contents["fernet_key"] = settings.fernet_key
            elif fernet_file.exists():
                contents["fernet_key"] = fernet_file.read_text().strip()
            else:
                contents["fernet_key"] = Fernet.generate_key().decode()
            if bank_key_file:
                contents["enable_banking_key"] = bank_key_file.read_text()

            salt = secrets.token_bytes(16)
            token = _password_key(password, salt, SCRYPT).encrypt(json.dumps(contents).encode())
            sealed = json.dumps(
                {"salt": base64.b64encode(salt).decode(), "scrypt": SCRYPT, "secrets": token.decode()}
            )

            session.engine.dispose()
            partial = self.database.with_suffix(".partial")
            partial.unlink(missing_ok=True)
            try:
                _encrypt_copy(plain, partial, database_key)
                partial.rename(self.database)
                temp = self.file.with_suffix(".tmp")
                temp.write_text(sealed)
                os.replace(temp, self.file)  # from here on the app is protected
            except Exception as exc:
                partial.unlink(missing_ok=True)
                self.database.unlink(missing_ok=True)
                raise VaultError(f"Nothing was changed: encryption failed ({exc})") from exc

            session.use_engine(session.encrypted_engine(self.database, database_key))
            self._secrets = contents

            readable = [plain, *(Path(f"{plain}{suffix}") for suffix in ("-wal", "-shm")), fernet_file]
            # A key kept outside the data folder may be shared with something else.
            if bank_key_file and bank_key_file.resolve().is_relative_to(self.data_dir.resolve()):
                readable.append(bank_key_file)
            leftovers = []
            for path in readable:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    leftovers.append(path.name)
            return leftovers


def _encrypt_copy(plain: Path, target: Path, key: bytes) -> None:
    """Copy into an encrypted database and check that every row arrived."""
    from sqlcipher3 import dbapi2 as sqlcipher

    connection = sqlcipher.connect(str(plain))
    try:
        connection.execute(f"ATTACH DATABASE ? AS target KEY \"x'{key.hex()}'\"", (str(target),))
        connection.execute("SELECT sqlcipher_export('target')")
        tables = [
            name
            for (name,) in connection.execute(
                "SELECT name FROM main.sqlite_master WHERE type = 'table'"
            )
        ]
        for table in tables:
            before, after = (
                connection.execute(f'SELECT count(*) FROM {schema}."{table}"').fetchone()[0]
                for schema in ("main", "target")
            )
            if before != after:
                raise VaultError(f"row count differs in {table}")
        if connection.execute("PRAGMA target.cipher_integrity_check").fetchall():
            raise VaultError("integrity check failed")
        connection.commit()
        connection.execute("DETACH DATABASE target")
    finally:
        connection.close()


vault = Vault(DATA_DIR)


def unlock_in_terminal() -> None:
    """For scripts: ask for the password when protection is on."""
    if vault.enabled:
        vault.unlock(getpass.getpass("Finance Hub password: "))
