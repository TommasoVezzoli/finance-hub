"""Show which categorization-relevant fields each connected bank actually fills in.

Prints counts only: no amounts, descriptions, names, IBANs or account ids, so the
output is safe to share. Nothing is written to the database. Each run counts towards
the bank's daily access limit.

Usage (from backend/): python -m scripts.check_bank_fields
"""

from collections import Counter
from datetime import date, timedelta

import httpx
from sqlalchemy import select

from app.connectors import enablebanking
from app.db.models import Connection, ConnectionStatus, Provider
from app.db.session import SessionLocal
from app.services.crypto import decrypt_dict
from app.services.vault import unlock_in_terminal

PAGE_CAP = 3  # a sample is enough to see whether a field is used at all

FIELDS = {
    "merchant category code": lambda tx: tx.get("merchant_category_code"),
    "bank transaction code": lambda tx: any((tx.get("bank_transaction_code") or {}).values()),
    "description text": lambda tx: any(tx.get("remittance_information") or []),
    "merchant/counterparty": lambda tx: (tx.get("creditor") or {}).get("name")
    or (tx.get("debtor") or {}).get("name"),
}


def count_fields(transactions: list[dict]) -> Counter:
    return Counter(
        name for tx in transactions for name, value_of in FIELDS.items() if value_of(tx)
    )


def fetch_sample(client: httpx.Client, uid: str, since: date) -> list[dict]:
    transactions: list[dict] = []
    params = {"date_from": since.isoformat()}
    for _ in range(PAGE_CAP):
        resp = client.get(f"/accounts/{uid}/transactions", params=params)
        resp.raise_for_status()
        data = resp.json()
        transactions.extend(data.get("transactions", []))
        if not data.get("continuation_key"):
            break
        params["continuation_key"] = data["continuation_key"]
    return transactions


def report(banks: list[tuple[str, list[str]]], client: httpx.Client) -> list[str]:
    """One block per account. `banks` is (bank name, account uids)."""
    since = date.today() - timedelta(days=89)
    lines: list[str] = []
    for bank, uids in banks:
        for number, uid in enumerate(uids, start=1):
            title = f"{bank}, account {number}"
            try:
                transactions = fetch_sample(client, uid, since)
            except httpx.HTTPStatusError as exc:
                # Status only: the URL and response body can identify the account.
                lines.append(f"{title}: bank request failed (HTTP {exc.response.status_code})")
                continue
            except httpx.HTTPError as exc:
                lines.append(f"{title}: bank request failed ({type(exc).__name__})")
                continue
            lines.append(f"{title}: {len(transactions)} transactions checked")
            counts = count_fields(transactions)
            lines.extend(f"    {name}: {counts[name]}" for name in FIELDS)
    return lines


def main() -> None:
    unlock_in_terminal()
    with SessionLocal() as db:
        connections = db.scalars(
            select(Connection).where(
                Connection.status == ConnectionStatus.active,
                Connection.provider.not_in([Provider.trade_republic, Provider.scalable]),
            )
        ).all()
        banks = [
            (c.name, [a["uid"] for a in decrypt_dict(c.encrypted_data).get("accounts", [])])
            for c in connections
        ]
    if not banks:
        print("No connected banks found.")
        return
    with enablebanking._client() as client:
        print("\n".join(report(banks, client)))


if __name__ == "__main__":
    main()
