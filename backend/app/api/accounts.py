from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import AccountIn, AccountOut, AccountUpdate
from app.db.models import Account
from app.db.session import get_db
from app.services import networth

router = APIRouter(prefix="/api/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountOut])
def list_accounts(include_inactive: bool = False, db: Session = Depends(get_db)):
    query = select(Account).order_by(Account.kind, Account.name)
    if not include_inactive:
        query = query.where(Account.is_active.is_(True))
    return db.scalars(query).all()


@router.post("", response_model=AccountOut, status_code=201)
def create_account(payload: AccountIn, db: Session = Depends(get_db)):
    account = Account(**payload.model_dump())
    if account.start_date:
        account.start_value = account.current_balance
    db.add(account)
    db.commit()
    networth.take_snapshots(db)  # so today's chart point matches the headline
    return account


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(account_id: int, payload: AccountUpdate, db: Session = Depends(get_db)):
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(account, key, value)
    if payload.current_balance is not None and account.start_date:
        # A corrected value restarts the schedule from today.
        account.start_value = payload.current_balance
        account.start_date = date.today()
    db.commit()
    networth.take_snapshots(db)
    return account


@router.delete("/{account_id}", status_code=204)
def delete_account(account_id: int, db: Session = Depends(get_db)):
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    if account.connection_id is not None:
        raise HTTPException(400, "Connected accounts are removed by deleting their connection")
    db.delete(account)
    db.commit()
