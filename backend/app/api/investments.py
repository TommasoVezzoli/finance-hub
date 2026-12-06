from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.schemas import InstrumentMapIn
from app.db.models import InstrumentMap
from app.db.session import get_db
from app.services.market import refresh_position_prices
from app.services.portfolio import position_rows

router = APIRouter(prefix="/api/investments", tags=["investments"])


@router.get("/positions")
def list_positions(db: Session = Depends(get_db)):
    return position_rows(db)


@router.post("/refresh")
def refresh_prices(db: Session = Depends(get_db)):
    updated = refresh_position_prices(db)
    return {"updated": updated}


@router.put("/instruments/{isin}")
def override_instrument(isin: str, payload: InstrumentMapIn, db: Session = Depends(get_db)):
    if len(isin) != 12:
        raise HTTPException(400, "Invalid ISIN")
    db.merge(
        InstrumentMap(
            isin=isin, yahoo_ticker=payload.yahoo_ticker, resolved_automatically=False
        )
    )
    db.commit()
    return {"isin": isin, "yahoo_ticker": payload.yahoo_ticker}
