from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


def test_account_crud_and_dashboard(client):
    resp = client.post(
        "/api/accounts",
        json={"name": "UniCredit", "kind": "checking", "current_balance": "1000.00"},
    )
    assert resp.status_code == 201
    resp = client.post(
        "/api/accounts",
        json={"name": "Loan", "kind": "liability", "current_balance": "400.00"},
    )
    assert resp.status_code == 201

    summary = client.get("/api/dashboard/summary").json()
    # Headline net worth is liquid wealth; the loan is reported but not subtracted.
    assert summary["net_worth"] == 1000.0
    assert summary["cash"] == 1000.0
    assert summary["debts"] == 400.0


def test_import_preview_and_commit_flow(client):
    account_id = client.post(
        "/api/accounts", json={"name": "Conto", "kind": "checking"}
    ).json()["id"]

    csv_bytes = (FIXTURES / "unicredit_generic.csv").read_bytes()
    preview = client.post(
        "/api/import/preview",
        files={"file": ("estratto.csv", csv_bytes, "text/csv")},
        data={"preset": "generic"},
    )
    assert preview.status_code == 200
    assert preview.json()["parsed_count"] == 4

    commit = client.post(
        "/api/import/commit",
        files={"file": ("estratto.csv", csv_bytes, "text/csv")},
        data={"preset": "generic", "account_id": str(account_id)},
    )
    assert commit.status_code == 200
    assert commit.json()["imported"] == 4

    again = client.post(
        "/api/import/commit",
        files={"file": ("estratto.csv", csv_bytes, "text/csv")},
        data={"preset": "generic", "account_id": str(account_id)},
    )
    assert again.json()["imported"] == 0
    assert again.json()["skipped_duplicates"] == 4

    txs = client.get("/api/transactions").json()
    assert txs["total"] == 4
    # seeded rules categorized the salary row
    salary = next(t for t in txs["items"] if t["amount"] == "1850.00" or float(t["amount"]) == 1850.0)
    assert salary["category_id"] is not None


def test_rule_creation_applies_retroactively(client):
    account_id = client.post(
        "/api/accounts", json={"name": "Conto", "kind": "checking"}
    ).json()["id"]
    client.post(
        "/api/transactions",
        json={
            "account_id": account_id,
            "booking_date": "2026-06-01",
            "amount": "-15.00",
            "description": "BAR PASTICCERIA LUIGI",
        },
    )
    categories = client.get("/api/categories").json()
    dining = next(c for c in categories if c["name"] == "Dining")
    client.post("/api/rules", json={"category_id": dining["id"], "pattern": "pasticceria"})
    txs = client.get("/api/transactions").json()["items"]
    assert txs[0]["category_id"] == dining["id"]
