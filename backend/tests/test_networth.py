from datetime import date
from decimal import Decimal

from app.db.models import Account, AccountKind, Position
from app.services import networth


def _accounts(db):
    checking = Account(
        name="UniCredit", kind=AccountKind.checking, current_balance=Decimal("2500.00")
    )
    wallet = Account(name="Hype", kind=AccountKind.wallet, current_balance=Decimal("150.00"))
    loan = Account(
        name="Student loan", kind=AccountKind.liability, current_balance=Decimal("1000.00")
    )
    broker = Account(
        name="Trade Republic", kind=AccountKind.investment, current_balance=Decimal("100.00")
    )
    db.add_all([checking, wallet, loan, broker])
    db.flush()
    db.add(
        Position(
            account_id=broker.id,
            isin="IE00BK5BQT80",
            name="Vanguard FTSE All-World",
            quantity=Decimal("10"),
            avg_cost=Decimal("100.00"),
            last_price=Decimal("120.50"),
        )
    )
    db.commit()


def test_summary_math(db):
    _accounts(db)
    s = networth.summary(db)
    # Broker cash (100) counts as cash; investments are positions only.
    assert s["cash"] == 2650.0 + 100.0
    assert s["investments"] == 10 * 120.50
    assert s["debts"] == 1000.0
    assert s["liquid"] == 2750.0 + 1205.0
    assert s["net_worth"] == 2750.0 + 1205.0 - 1000.0


def test_snapshots_and_history(db):
    _accounts(db)
    networth.take_snapshots(db, on=date(2026, 6, 1))
    networth.take_snapshots(db, on=date(2026, 6, 2))
    # idempotent per day
    networth.take_snapshots(db, on=date(2026, 6, 2))
    series = networth.history(db, days=3650)
    assert len(series) == 2
    # cash 2650 + broker (100 + 1205) - loan 1000
    assert series[-1]["net_worth"] == 2955.0


def _asset(**kwargs):
    return Account(name="Car", kind=AccountKind.asset, start_date=date(2024, 1, 1), **kwargs)


def test_belongings_lose_value_every_year():
    car = _asset(start_value=Decimal("10000"), yearly_rate_pct=Decimal("20"))
    assert car.scheduled_value(date(2023, 12, 31)) is None
    assert car.scheduled_value(date(2024, 1, 1)) == Decimal("10000.00")
    assert abs(car.scheduled_value(date(2025, 1, 1)) - 8000) < 10
    assert abs(car.scheduled_value(date(2026, 1, 1)) - 6400) < 10


def test_debts_shrink_with_payments_and_grow_with_interest():
    loan = Account(
        name="Loan",
        kind=AccountKind.liability,
        start_value=Decimal("1200"),
        start_date=date(2026, 1, 15),
        monthly_payment=Decimal("100"),
    )
    assert loan.scheduled_value(date(2026, 2, 14)) == Decimal("1200.00")
    assert loan.scheduled_value(date(2026, 2, 15)) == Decimal("1100.00")
    assert loan.scheduled_value(date(2027, 1, 15)) == 0
    assert loan.scheduled_value(date(2030, 1, 1)) == 0  # never negative

    loan.yearly_rate_pct = Decimal("12")  # 1% a month
    assert loan.scheduled_value(date(2026, 2, 15)) == Decimal("1112.00")


def test_a_car_added_today_is_in_the_past_chart_too(db):
    _accounts(db)
    db.add(_asset(current_balance=10000, start_value=Decimal("10000"), yearly_rate_pct=0))
    db.commit()
    networth.take_snapshots(db, on=date(2026, 6, 1))
    assert networth.history(db, days=3650)[0]["net_worth"] == 2955.0 + 10000.0
    assert networth.summary(db)["belongings"] == 10000.0


def test_schedule_through_the_api(client):
    def add(**payload):
        return client.post("/api/accounts", json={"name": "X", "current_balance": "5000", **payload})

    today = date.today().isoformat()
    car = add(kind="asset", start_date="2020-01-01", yearly_rate_pct="15").json()
    assert 0 < float(car["value_today"]) < 5000
    # Correcting the value restarts the schedule from today.
    fixed = client.patch(f"/api/accounts/{car['id']}", json={"current_balance": "3000"}).json()
    assert (fixed["value_today"], fixed["start_date"]) == ("3000.00", today)
    history = client.get("/api/dashboard/networth-history").json()
    assert history[-1]["net_worth"] == client.get("/api/dashboard/summary").json()["net_worth"]

    for wrong in (
        {"kind": "asset", "yearly_rate_pct": "15"},  # no date
        {"kind": "asset", "start_date": "2999-01-01"},
        {"kind": "asset", "start_date": today, "monthly_payment": "10"},
        {"kind": "checking", "start_date": today},
        {"kind": "liability", "current_balance": "-5"},
    ):
        assert add(**wrong).status_code == 422, wrong
