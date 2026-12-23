"""Show which Scalable products hold something, without amounts, names or ids.

Usage, from backend/:  .venv/Scripts/python.exe -m scripts.check_scalable [portfolio id]

Scalable's program lists only personal portfolios, not joint or children's ones. Give a
portfolio id to check one that is not listed.

Prints only counts, yes/no and error codes, so the output is safe to share. It reads from
Scalable's program directly: the database is not opened and no password is needed.
"""

import json
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation

from app.connectors.scalable import TIMEOUT_SECONDS, program_path


def ask(*command: str) -> tuple[dict, str | None]:
    """The answer, and an error code when there is none."""
    try:
        done = subprocess.run(
            [str(program_path()), *command, "--json"],
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
            stdin=subprocess.DEVNULL,
        )
        answer = json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {}, type(exc).__name__
    if answer.get("ok"):
        return answer.get("data") or {}, None
    code = str((answer.get("error") or {}).get("code"))
    return {}, code if re.fullmatch(r"[a-z_]+", code) else "unknown error"


def filled(value) -> str:
    if value is None:
        return "not reported"
    try:
        return "yes" if Decimal(str(value)) != 0 else "zero"
    except InvalidOperation:
        return "unreadable"


def count(rows: list | None, key: str) -> int:
    return sum(filled(row.get(key)) == "yes" for row in rows or [])


def show(label: str, text: object, error: str | None) -> None:
    print(f"{label:<34}{f'error: {error}' if error else text}")


def main() -> None:
    data, error = ask("broker", "portfolios")
    ids = [portfolio.get("portfolio_id") for portfolio in data.get("portfolios") or []]
    show("Broker portfolios", len(ids), error)
    if len(sys.argv) > 1:
        given = sys.argv[1].strip()
        show("The id you gave", "listed above" if given in ids else "not listed", None)
        ids = [given]
    for number, portfolio_id in enumerate(ids, start=1):
        chosen = f"--portfolio-id={portfolio_id}"
        held, error = ask("broker", "holdings", chosen)
        items, coins = held.get("items") or [], held.get("crypto_items") or []
        show(
            f"  {number}: securities",
            f"{len(items)} listed, {count(items, 'quantity')} with a quantity, "
            f"{count(items, 'pending_quantity')} pending, {count(items, 'valuation')} with a value",
            error,
        )
        owned = count([coin.get("position") or {} for coin in coins], "filled")
        show(f"  {number}: crypto", f"{len(coins)} listed, {owned} with a quantity", error)
        cash, error = ask("broker", "cash-breakdown", chosen)
        show(f"  {number}: cash", filled(cash.get("cash_balance")), error)
        overview, error = ask("broker", "overview", chosen)
        total = (overview.get("valuation") or {}).get("total")
        updated = (overview.get("timestamps") or {}).get("inventory_timestamp_utc")
        show(f"  {number}: total value", filled(total), error)
        show(f"  {number}: holdings ever updated", "yes" if updated else "no", error)
        history, error = ask("broker", "transactions", chosen)
        show(f"  {number}: has transactions", "yes" if history.get("items") else "no", error)

    data, error = ask("wealth", "portfolios")
    show("Managed (Wealth) portfolios", len(data.get("portfolios") or []), error)
    data, error = ask("overnight")
    show("Overnight savings", filled((data.get("result") or {}).get("balance")), error)
    data, error = ask("fixed-term", "list")
    show("Fixed-term accounts", len(data.get("accounts") or []), error)
    data, error = ask("retirement", "overview")
    show("Retirement account", data.get("status"), error)


if __name__ == "__main__":
    main()
