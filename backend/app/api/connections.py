"""Connection management: Enable Banking consent flow, Trade Republic pairing, sync."""

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import EBStartAuthIn, TRPairCompleteIn, TRPairStartIn
from app.config import settings
from app.db.models import Account, Connection, ConnectionStatus, Provider
from app.db.session import get_db
from app.services.crypto import decrypt_dict, encrypt_dict
from app.services.savings import stop_following
from app.services.sync import sync_all, sync_connection

router = APIRouter(prefix="/api/connections", tags=["connections"])

NOT_ENABLE_BANKING = {Provider.trade_republic, Provider.scalable}

# The Enable Banking application registers https://localhost:3000/api/enablebanking/callback
# (no "/connections" segment), so the consent callback also lives outside the prefix.
alias_router = APIRouter(tags=["connections"])


@router.get("")
def list_connections(db: Session = Depends(get_db)):
    connections = db.scalars(select(Connection).order_by(Connection.id)).all()
    return [
        {
            "id": c.id,
            "provider": c.provider.value,
            "name": c.name,
            "status": c.status.value,
            "consent_expires_at": c.consent_expires_at.isoformat()
            if c.consent_expires_at
            else None,
            "last_error": c.last_error,
            "accounts": [{"id": a.id, "name": a.name} for a in c.accounts],
        }
        for c in connections
    ]


@router.delete("/{connection_id}", status_code=204)
def delete_connection(connection_id: int, db: Session = Depends(get_db)):
    connection = db.get(Connection, connection_id)
    if connection is None:
        raise HTTPException(404, "Connection not found")
    for account in connection.accounts:
        stop_following(db, account.id)
        db.delete(account)  # cascades to transactions/positions
    db.delete(connection)
    db.commit()


@router.post("/{connection_id}/sync")
def trigger_sync(connection_id: int, db: Session = Depends(get_db)):
    connection = db.get(Connection, connection_id)
    if connection is None:
        raise HTTPException(404, "Connection not found")
    try:
        return sync_connection(db, connection)
    except Exception as exc:
        raise HTTPException(502, f"Sync failed: {exc}")


@router.post("/sync-all")
def trigger_sync_all(db: Session = Depends(get_db)):
    return sync_all(db)


# --- Enable Banking (UniCredit, Hype, ... via PSD2) ---------------------------------


@router.get("/enablebanking/banks")
def list_banks(country: str = "IT"):
    from app.connectors import enablebanking

    try:
        aspsps = enablebanking.list_aspsps(country)
    except Exception as exc:
        raise HTTPException(502, str(exc))
    return [
        {"name": a.get("name"), "country": a.get("country"), "logo": a.get("logo")}
        for a in aspsps
    ]


@router.post("/enablebanking/connect")
def start_bank_connection(payload: EBStartAuthIn, db: Session = Depends(get_db)):
    """Create a pending connection and return the bank's authorization URL."""
    from app.connectors import enablebanking

    connection = Connection(
        provider=Provider.unicredit
        if "unicredit" in payload.aspsp_name.lower()
        else Provider.hype
        if "hype" in payload.aspsp_name.lower()
        else Provider.enablebanking,
        name=payload.aspsp_name,
        status=ConnectionStatus.pending,
        encrypted_data=encrypt_dict(
            {"aspsp_name": payload.aspsp_name, "country": payload.aspsp_country}
        ),
    )
    db.add(connection)
    db.commit()
    try:
        url = _start_consent(db, connection)
    except Exception as exc:
        db.delete(connection)
        db.commit()
        raise HTTPException(502, str(exc))
    return {"connection_id": connection.id, "authorization_url": url}


@router.post("/{connection_id}/reconnect")
def reconnect_bank(connection_id: int, db: Session = Depends(get_db)):
    """Renew the bank's consent. Accounts and transactions stay, and older history is loaded."""
    connection = db.get(Connection, connection_id)
    if connection is None:
        raise HTTPException(404, "Connection not found")
    if connection.provider in NOT_ENABLE_BANKING:
        raise HTTPException(400, "This connection does not use a bank consent")
    try:
        return {"authorization_url": _start_consent(db, connection)}
    except Exception as exc:
        raise HTTPException(502, str(exc))


def _start_consent(db: Session, connection: Connection) -> str:
    """The current session keeps working until the bank confirms the new one."""
    from app.connectors import enablebanking

    data = decrypt_dict(connection.encrypted_data)
    bank = data.get("aspsp_name") or connection.name
    country = data.get("country") or settings.enable_banking_country
    state = secrets.token_urlsafe(24)
    url = enablebanking.start_auth(bank, country, state)
    connection.encrypted_data = encrypt_dict(
        {**data, "aspsp_name": bank, "country": country, "state": state}
    )
    db.commit()
    return url


def _keep_known_accounts(connection: Connection, old: list[dict], new: list[dict]) -> None:
    """Banks hand out new account ids with every consent: move the stored accounts over."""

    def same(*fields):
        return lambda a, b: a.get("iban") and all(a.get(f) == b.get(f) for f in ("iban", *fields))

    def no_iban_but_only_one(*fields):
        def key(a):
            return tuple(a.get(f) for f in fields)

        return lambda a, b: (
            not (a.get("iban") and b.get("iban"))
            and key(a) == key(b)
            and [key(x) for x in old].count(key(a)) == 1
            and [key(x) for x in new].count(key(b)) == 1
        )

    old, new = list(old), list(new)
    # Strictest first, because a savings pocket can share its IBAN with the current account.
    for is_same in (
        same("currency", "product", "cash_account_type"),
        same("currency"),
        no_iban_but_only_one("currency", "product"),
        lambda a, b: len(old) == len(new) == 1 and not (a.get("iban") and b.get("iban")),
    ):
        for after in list(new):
            before = next((o for o in old if is_same(o, after)), None)
            if before is None:
                continue
            old.remove(before)
            new.remove(after)
            after["name"] = before.get("name") or after["name"]
            for account in connection.accounts:
                # Also covers "<uid>:credit-line:0".
                uid, separator, rest = (account.external_id or "").partition(":")
                if uid and uid == before.get("uid"):
                    account.external_id = f"{after['uid']}{separator}{rest}"


@router.get("/enablebanking/callback")
@alias_router.get("/api/enablebanking/callback")
def bank_callback(code: str | None = None, state: str | None = None, error: str | None = None, db: Session = Depends(get_db)):
    """Bank redirect target: exchange code for a session and activate the connection."""
    from app.connectors import enablebanking

    candidates = db.scalars(
        select(Connection).where(
            Connection.provider.not_in(NOT_ENABLE_BANKING),
            Connection.encrypted_data.is_not(None),
        )
    ).all()
    connection = next(
        (c for c in candidates if state and decrypt_dict(c.encrypted_data).get("state") == state),
        None,
    )
    if connection is None:
        raise HTTPException(404, "No pending connection matches this authorization")
    previous = decrypt_dict(connection.encrypted_data)
    previous.pop("state")  # usable once
    reconnecting = bool(previous.get("session_id"))
    connection.encrypted_data = encrypt_dict(previous)
    db.commit()
    if error or not code:
        if not reconnecting:  # otherwise the old consent simply stays in use
            connection.status = ConnectionStatus.error
            connection.last_error = error or "Authorization was denied"
            db.commit()
        return RedirectResponse(f"{settings.frontend_origin}/accounts?connected=error")

    session = enablebanking.create_session(code)
    raw_accounts = session.get("accounts") or []
    if not raw_accounts and session.get("session_id"):
        # Some ASPSPs return accounts only on the session resource, not at creation.
        details = enablebanking.get_session(session["session_id"])
        raw_accounts = details.get("accounts_data") or details.get("accounts") or []

    accounts_meta = []
    for acc in raw_accounts:
        if isinstance(acc, str):  # session detail may list bare uids
            accounts_meta.append({"uid": acc, "iban": None, "name": None, "currency": "EUR"})
            continue
        identification = acc.get("account_id") or {}
        accounts_meta.append(
            {
                "uid": acc.get("uid"),
                "iban": identification.get("iban"),
                "name": None,  # display name assigned below
                "holder": acc.get("name"),
                "product": acc.get("product"),
                "currency": acc.get("currency", "EUR"),
                "cash_account_type": acc.get("cash_account_type"),
                "usage": acc.get("usage"),
            }
        )

    # Banks report holder names or raw IBANs here; prefer the bank's name as the
    # display name, disambiguating with the IBAN tail when there are several accounts.
    bank_name = connection.name.title() if connection.name.isupper() else connection.name
    for meta in accounts_meta:
        label = bank_name
        if meta.get("product"):
            label = f"{bank_name} {meta['product']}"
        elif meta.get("cash_account_type") == "SVGS":
            label = f"{bank_name} savings"
        if len(accounts_meta) > 1 and meta.get("iban"):
            label = f"{label} ·{meta['iban'][-4:]}"
        meta["name"] = label

    if not accounts_meta:
        # Typical cause on Restricted Production apps: the bank reported an account
        # whose IBAN does not exactly match one linked to the application, so Enable
        # Banking stripped it from the response.
        if not reconnecting:
            connection.status = ConnectionStatus.error
        connection.last_error = (
            "Consent succeeded but Enable Banking returned no accounts. On a Restricted "
            "Production app this usually means the IBAN linked to the application does not "
            "exactly match the one the bank reports. Check the linked IBAN in the Enable "
            "Banking control panel, then delete this connection and reconnect."
        )
        db.commit()
        return RedirectResponse(f"{settings.frontend_origin}/accounts?connected=noaccounts")

    valid_until = (session.get("access") or {}).get("valid_until")
    _keep_known_accounts(connection, previous.get("accounts") or [], accounts_meta)
    connection.encrypted_data = encrypt_dict(
        {
            "session_id": session.get("session_id"),
            "accounts": accounts_meta,
            "aspsp_name": previous.get("aspsp_name") or connection.name,
            "country": previous.get("country"),
            "history_pending": True,  # the sync below asks for everything the bank has
        }
    )
    connection.status = ConnectionStatus.active
    if valid_until:
        try:
            connection.consent_expires_at = datetime.fromisoformat(
                valid_until.replace("Z", "+00:00")
            ).replace(tzinfo=None)
        except ValueError:
            connection.consent_expires_at = datetime.utcnow() + timedelta(days=90)
    db.commit()

    try:
        sync_connection(db, connection)
    except Exception:
        # The reason is shown via connection.last_error.
        return RedirectResponse(f"{settings.frontend_origin}/accounts?connected=nosync")

    return RedirectResponse(f"{settings.frontend_origin}/accounts?connected=ok")


# --- Scalable Capital (official command-line program) ----------------------------------


@router.get("/scalable/status")
def scalable_status():
    """What is still missing before a sync can work, with the commands to run."""
    from app.connectors import scalable

    program = scalable.program_path()
    return {"installed": program.exists(), "program": str(program)}


@router.post("/scalable/connect")
def connect_scalable(db: Session = Depends(get_db)):
    """Sync with the login already made in the terminal. Also used after logging in again."""
    connection = db.scalars(
        select(Connection).where(Connection.provider == Provider.scalable)
    ).first()
    is_new = connection is None
    if is_new:
        connection = Connection(provider=Provider.scalable, name="Scalable Capital")
        db.add(connection)
        db.commit()
    try:
        return {"connection_id": connection.id, "sync": sync_connection(db, connection)}
    except Exception as exc:
        if is_new:
            db.delete(connection)
            db.commit()
        raise HTTPException(502, str(exc))


# --- Trade Republic (unofficial API via pytr) ---------------------------------------


@router.post("/traderepublic/pair")
def tr_pair_start(payload: TRPairStartIn, db: Session = Depends(get_db)):
    """Store credentials (encrypted) and trigger the 4-digit code challenge."""
    from app.connectors import traderepublic

    try:
        countdown = traderepublic.start_login(payload.phone_no, payload.pin)
    except Exception as exc:
        raise HTTPException(502, str(exc))

    connection = db.scalars(
        select(Connection).where(Connection.provider == Provider.trade_republic)
    ).first()
    if connection is None:
        connection = Connection(provider=Provider.trade_republic, name="Trade Republic")
        db.add(connection)
    connection.status = ConnectionStatus.pending
    connection.encrypted_data = encrypt_dict(
        {"phone_no": payload.phone_no, "pin": payload.pin}
    )
    db.commit()
    return {"connection_id": connection.id, "countdown": countdown}


@router.post("/traderepublic/complete")
def tr_pair_complete(payload: TRPairCompleteIn, db: Session = Depends(get_db)):
    from app.connectors import traderepublic

    connection = db.get(Connection, payload.connection_id)
    if connection is None or connection.provider != Provider.trade_republic:
        raise HTTPException(404, "Trade Republic connection not found")
    creds = decrypt_dict(connection.encrypted_data)
    try:
        traderepublic.complete_login(creds["phone_no"], creds["pin"], payload.code)
    except Exception as exc:
        raise HTTPException(502, str(exc))
    connection.status = ConnectionStatus.active
    db.commit()
    try:
        stats = sync_connection(db, connection)
    except Exception as exc:
        stats = {"warning": f"Paired, but first sync failed: {exc}"}
    return {"status": "active", "sync": stats}
