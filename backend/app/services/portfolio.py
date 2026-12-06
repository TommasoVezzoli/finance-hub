"""Position rows with valuation, shared by the investments API and the AI advisor."""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.db.models import Account, AccountKind, InstrumentMap, Position


def position_rows(db: Session) -> list[dict]:
    positions = db.scalars(
        select(Position)
        .options(joinedload(Position.account))
        .join(Account)
        .where(Account.kind == AccountKind.investment, Position.quantity > 0)
        .order_by(Position.name)
    ).all()
    tickers = {m.isin: m.yahoo_ticker for m in db.scalars(select(InstrumentMap)).all()}
    out = []
    for p in positions:
        # Unpriced positions (unlisted funds) fall back to cost so they still count.
        effective_price = p.last_price if p.last_price is not None else p.avg_cost
        value = float(p.quantity * effective_price) if effective_price is not None else None
        cost = float(p.quantity * p.avg_cost) if p.avg_cost is not None else None
        pnl = value - cost if value is not None and cost is not None else None
        out.append(
            {
                "id": p.id,
                "account_id": p.account_id,
                "account": p.account.name,
                "isin": p.isin,
                "name": p.name,
                "ticker": tickers.get(p.isin),
                "quantity": float(p.quantity),
                "avg_cost": float(p.avg_cost) if p.avg_cost is not None else None,
                "last_price": float(p.last_price) if p.last_price is not None else None,
                "last_price_at": p.last_price_at.isoformat() if p.last_price_at else None,
                "value": value,
                "cost": cost,
                "pnl": pnl,
                "pnl_pct": (pnl / cost * 100) if pnl is not None and cost else None,
            }
        )
    return out
