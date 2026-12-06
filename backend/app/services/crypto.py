"""Encryption of connection credentials at rest (Fernet)."""

import json
import os
from functools import lru_cache

from cryptography.fernet import Fernet

from app.config import DATA_DIR, settings

_KEY_FILE = DATA_DIR / ".fernet.key"


@lru_cache(maxsize=1)
def get_fernet() -> Fernet:
    if settings.fernet_key:
        return Fernet(settings.fernet_key.encode())
    if _KEY_FILE.exists():
        return Fernet(_KEY_FILE.read_bytes())
    key = Fernet.generate_key()
    _KEY_FILE.write_bytes(key)
    os.chmod(_KEY_FILE, 0o600)
    return Fernet(key)


def encrypt_dict(data: dict) -> str:
    return get_fernet().encrypt(json.dumps(data).encode()).decode()


def decrypt_dict(token: str | None) -> dict:
    if not token:
        return {}
    return json.loads(get_fernet().decrypt(token.encode()))
