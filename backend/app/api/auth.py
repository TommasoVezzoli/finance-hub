"""Password protection: set it up, unlock, lock."""

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr

from app.api.guard import SESSION_COOKIE, session_token
from app.db.init import init_db
from app.services.vault import VaultError, WrongPasswordError, vault

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SetupIn(BaseModel):
    password: SecretStr = Field(min_length=12, max_length=256)


class UnlockIn(BaseModel):
    password: SecretStr = Field(min_length=1, max_length=256)


def _start_session(response: Response) -> None:
    response.set_cookie(SESSION_COOKIE, vault.new_session(), httponly=True, samesite="strict")


@router.get("/status")
def status(request: Request):
    return {
        "protected": vault.enabled,
        "unlocked": not vault.enabled or vault.check_session(session_token(request.headers)),
    }


@router.post("/setup")
def setup(payload: SetupIn, response: Response):
    """Encrypt the database and keys, then remove the readable originals."""
    try:
        leftovers = vault.create(payload.password.get_secret_value())
    except VaultError as exc:
        raise HTTPException(409, str(exc))
    _start_session(response)
    return {"leftovers": leftovers}


@router.post("/unlock")
def unlock(payload: UnlockIn, response: Response):
    try:
        opened = vault.unlock(payload.password.get_secret_value())
    except WrongPasswordError:
        raise HTTPException(403, "Wrong password")
    except VaultError as exc:
        raise HTTPException(409, str(exc))
    if opened:
        init_db()
    _start_session(response)
    return {"status": "unlocked"}


@router.post("/lock", status_code=204)
def lock(response: Response):
    vault.end_sessions()
    response.delete_cookie(SESSION_COOKIE)
