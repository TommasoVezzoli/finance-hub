"""AI investment advisor: read-only tool registry + agentic chat loop.

Privacy guard: every tool returns aggregates, names and descriptions only — never
``external_id``s, IBANs, or connection credentials. Free-tier LLM providers may train
on inputs, which is exactly why raw identifiers stay out of prompts.

All tools are read-only: nothing here mutates the database or calls broker/bank
write endpoints.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import date

import anyio.to_thread
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.models import AdvisorMessage, Category, Transaction
from app.services import networth, reports
from app.services.llm import LLMError, LLMRateLimitedError, get_driver
from app.services.market import fetch_quotes
from app.services.portfolio import position_rows

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 8
HISTORY_LIMIT = 20  # messages of context sent to the LLM
TOOL_RESULT_MAX_CHARS = 6000

RATE_LIMIT_MESSAGE = "The free tier limit was hit, try again in a minute."

# Frozen system prompt — today's date is injected as the LAST message, not here,
# so the prompt prefix stays byte-stable across requests.
SYSTEM_PROMPT = """\
You are the AI advisor inside Finance Hub, a self-hosted personal finance app. You answer \
questions about the user's actual finances (net worth, portfolio, spending, cashflow) and \
about markets, using the read-only tools provided.

Rules:
- The base currency is EUR. Amounts from tools are EUR unless stated otherwise.
- Portfolio and spending data come ONLY from tools — never invent or estimate numbers you \
did not retrieve. If a tool returns no data, say so.
- Cite which data you used (e.g. "based on your current positions and last month's spending").
- Always include practical caveats where relevant (market risk, data freshness, taxes).
- You provide educational analysis, not financial advice. NEVER recommend specific buy/sell \
actions as instructions — frame ideas as considerations the user may want to research.
- Respond in the user's language (Italian or English).\
"""


@dataclass
class Tool:
    name: str
    description: str  # prescriptive about WHEN to call it
    parameters: dict
    func: Callable[..., object]  # takes (db: Session, **arguments)


# ---------------------------------------------------------------------------
# Tool implementations (read-only; reuse the existing service layer)
# ---------------------------------------------------------------------------


def _net_worth_summary(db: Session) -> dict:
    summary = networth.summary(db)
    # Strip per-account ids; names + values are enough for analysis.
    summary["accounts"] = [
        {k: v for k, v in acc.items() if k != "id"} for acc in summary["accounts"]
    ]
    summary["history_90d"] = networth.history(db, days=90)
    return summary


def _positions(db: Session) -> list[dict]:
    return [{k: v for k, v in row.items() if k not in ("id", "account_id")} for row in position_rows(db)]


def _spending_by_category(db: Session, month: str) -> list[dict]:
    return reports.spending_by_category(db, month)


def _monthly_cashflow(db: Session, months: int = 12) -> list[dict]:
    return reports.monthly_cashflow(db, months=min(int(months), 60))


def _search_transactions(
    db: Session,
    query: str | None = None,
    category: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 20,
) -> list[dict]:
    stmt = select(Transaction).order_by(Transaction.booking_date.desc(), Transaction.id.desc())
    if query:
        pattern = f"%{query}%"
        stmt = stmt.where(
            or_(Transaction.description.ilike(pattern), Transaction.counterparty.ilike(pattern))
        )
    if category:
        cat = db.scalars(select(Category).where(Category.name.ilike(category))).first()
        if cat is None:
            return [{"error": f"unknown category '{category}'"}]
        stmt = stmt.where(Transaction.category_id == cat.id)
    if date_from:
        stmt = stmt.where(Transaction.booking_date >= date.fromisoformat(date_from))
    if date_to:
        stmt = stmt.where(Transaction.booking_date <= date.fromisoformat(date_to))
    rows = db.scalars(stmt.limit(max(1, min(int(limit), 50)))).all()
    return [
        {
            "date": t.booking_date.isoformat(),
            "amount": float(t.amount),
            "currency": t.currency,
            "description": t.description,
            "counterparty": t.counterparty,
            "category": t.category.name if t.category else None,
            "internal_transfer": t.is_internal_transfer,
            "excluded_from_analytics": t.excluded_from_analytics,
        }
        for t in rows
    ]


def _get_quote(db: Session, tickers: list[str]) -> dict:
    prices = fetch_quotes([str(t) for t in tickers][:20])
    return {ticker: float(price) for ticker, price in prices.items()}


def _price_history(db: Session, ticker: str, period: str = "3mo") -> dict:
    if period not in ("1mo", "3mo", "1y", "5y"):
        return {"error": "period must be one of 1mo, 3mo, 1y, 5y"}
    import yfinance as yf  # imported lazily: heavy dependency

    hist = yf.Ticker(ticker).history(period=period)
    if hist.empty:
        return {"ticker": ticker, "period": period, "points": []}
    closes = hist["Close"]
    step = max(1, len(closes) // 60)  # downsample to <=60 points
    points = [
        {"date": idx.date().isoformat(), "close": round(float(value), 4)}
        for idx, value in list(closes.items())[::step]
    ]
    return {"ticker": ticker, "period": period, "points": points}


MARKET_OVERVIEW_TICKERS = {
    "^GSPC": "S&P 500",
    "^STOXX50E": "Euro Stoxx 50",
    "FTSEMIB.MI": "FTSE MIB",
    "^IXIC": "Nasdaq Composite",
    "BTC-EUR": "Bitcoin (EUR)",
    "EURUSD=X": "EUR/USD",
}


def _market_overview(db: Session) -> list[dict]:
    import yfinance as yf

    out = []
    for ticker, label in MARKET_OVERVIEW_TICKERS.items():
        try:
            info = yf.Ticker(ticker).fast_info
            last, prev = info.last_price, info.previous_close
            change_pct = ((last - prev) / prev * 100) if last and prev else None
            out.append(
                {
                    "ticker": ticker,
                    "name": label,
                    "price": round(float(last), 4) if last else None,
                    "day_change_pct": round(change_pct, 2) if change_pct is not None else None,
                }
            )
        except Exception as exc:  # best-effort per index
            logger.warning("market overview fetch failed for %s: %s", ticker, exc)
    return out


def _instrument_news(db: Session, ticker: str, limit: int = 5) -> list[dict]:
    try:
        import yfinance as yf

        items = yf.Ticker(ticker).news or []
        out = []
        for item in items[: max(1, min(int(limit), 5))]:
            content = item.get("content") or item  # yfinance >=0.2.50 nests under "content"
            title = content.get("title")
            link = (content.get("canonicalUrl") or {}).get("url") or content.get("link")
            if title:
                out.append({"title": title, "url": link})
        return out
    except Exception as exc:  # best-effort: empty list on failure
        logger.warning("news fetch failed for %s: %s", ticker, exc)
        return []


TOOLS: list[Tool] = [
    Tool(
        name="get_net_worth_summary",
        description=(
            "Call this whenever the user asks about net worth, total wealth, account balances, "
            "debts, or how their finances are trending. Returns totals, per-account values and "
            "a 90-day net worth history. net_worth is cash + investments + belongings - debts "
            "(debts are reported as a positive amount owed); liquid is cash + investments only. "
            "Belongings are estimates."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        func=_net_worth_summary,
    ),
    Tool(
        name="get_positions",
        description=(
            "Call this whenever the user asks about their portfolio, investments, allocation, "
            "concentration or performance. Returns every position with quantity, average cost, "
            "latest price, market value and unrealized P/L in EUR."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        func=_positions,
    ),
    Tool(
        name="get_spending_by_category",
        description=(
            "Call this when the user asks where their money went or how much they spent on "
            "something in a given month. Returns expense totals per category for that month."
        ),
        parameters={
            "type": "object",
            "properties": {
                "month": {"type": "string", "description": "Month in YYYY-MM format"},
            },
            "required": ["month"],
        },
        func=_spending_by_category,
    ),
    Tool(
        name="get_monthly_cashflow",
        description=(
            "Call this when the user asks about income vs expenses, savings rate, or cashflow "
            "trends over time. Returns income and expense totals per month."
        ),
        parameters={
            "type": "object",
            "properties": {
                "months": {"type": "integer", "description": "How many months back (max 60)", "default": 12},
            },
            "required": [],
        },
        func=_monthly_cashflow,
    ),
    Tool(
        name="search_transactions",
        description=(
            "Call this to find specific transactions by text, category or date range — e.g. "
            "'how much did I pay for Netflix', 'show my Amazon orders'. Returns up to 50 rows."
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Text matched against description/counterparty"},
                "category": {"type": "string", "description": "Category name, e.g. Groceries"},
                "date_from": {"type": "string", "description": "ISO date YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "ISO date YYYY-MM-DD"},
                "limit": {"type": "integer", "description": "Max rows (<=50)", "default": 20},
            },
            "required": [],
        },
        func=_search_transactions,
    ),
    Tool(
        name="get_quote",
        description=(
            "Call this when you need the current market price of specific instruments. Takes "
            "Yahoo Finance tickers (e.g. VWCE.MI, AAPL, BTC-EUR); use the 'ticker' field from "
            "get_positions for the user's own holdings."
        ),
        parameters={
            "type": "object",
            "properties": {
                "tickers": {"type": "array", "items": {"type": "string"}, "description": "Yahoo tickers"},
            },
            "required": ["tickers"],
        },
        func=_get_quote,
    ),
    Tool(
        name="get_price_history",
        description=(
            "Call this when the user asks how an instrument has performed over time or you need "
            "a trend. Returns up to 60 closing prices for the period."
        ),
        parameters={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Yahoo ticker"},
                "period": {"type": "string", "enum": ["1mo", "3mo", "1y", "5y"], "default": "3mo"},
            },
            "required": ["ticker"],
        },
        func=_price_history,
    ),
    Tool(
        name="get_market_overview",
        description=(
            "Call this when the user asks what's moving in the market today or wants general "
            "market context. Returns price and day change for major indices, BTC-EUR and EUR/USD."
        ),
        parameters={"type": "object", "properties": {}, "required": []},
        func=_market_overview,
    ),
    Tool(
        name="get_instrument_news",
        description=(
            "Call this when the user asks for news about a specific instrument or you want "
            "recent headlines to explain a price move. Best-effort; may return an empty list."
        ),
        parameters={
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Yahoo ticker"},
                "limit": {"type": "integer", "description": "Max headlines (<=5)", "default": 5},
            },
            "required": ["ticker"],
        },
        func=_instrument_news,
    ),
]

TOOLS_BY_NAME = {t.name: t for t in TOOLS}


def tool_specs() -> list[dict]:
    return [
        {"name": t.name, "description": t.description, "parameters": t.parameters} for t in TOOLS
    ]


def execute_tool(db: Session, name: str, arguments_json: str) -> str:
    """Run one tool call; errors come back as {"error": ...} so the model can recover."""
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return json.dumps({"error": f"unknown tool '{name}'"})
    try:
        arguments = json.loads(arguments_json) if arguments_json.strip() else {}
        if arguments is None:
            arguments = {}  # some models send "null" for tools without parameters
        if not isinstance(arguments, dict):
            raise ValueError("arguments must be a JSON object")
    except (json.JSONDecodeError, ValueError) as exc:
        return json.dumps({"error": f"invalid arguments: {exc}"})
    try:
        result = tool.func(db, **arguments)
    except TypeError as exc:  # wrong/missing argument names
        return json.dumps({"error": f"invalid arguments: {exc}"})
    except Exception as exc:
        logger.exception("tool %s failed", name)
        return json.dumps({"error": str(exc)})
    payload = json.dumps(result, separators=(",", ":"), default=str)
    if len(payload) > TOOL_RESULT_MAX_CHARS:
        payload = payload[:TOOL_RESULT_MAX_CHARS] + " ...(truncated)"
    return payload


# ---------------------------------------------------------------------------
# Conversation persistence
# ---------------------------------------------------------------------------


def _save(db: Session, conversation_id: str, role: str, content: str, tool_payload: dict | None = None) -> None:
    db.add(
        AdvisorMessage(
            conversation_id=conversation_id, role=role, content=content, tool_payload=tool_payload
        )
    )
    db.commit()


def load_history(db: Session, conversation_id: str, limit: int = HISTORY_LIMIT) -> list[dict]:
    """Last `limit` stored messages in canonical (OpenAI-style) format."""
    rows = db.scalars(
        select(AdvisorMessage)
        .where(AdvisorMessage.conversation_id == conversation_id)
        .order_by(AdvisorMessage.id.desc())
        .limit(limit)
    ).all()[::-1]
    # A window must not start with orphan tool results (their tool_calls got cut off).
    while rows and rows[0].role == "tool":
        rows = rows[1:]
    messages: list[dict] = []
    for row in rows:
        if row.role == "assistant":
            msg: dict = {"role": "assistant", "content": row.content}
            if row.tool_payload and row.tool_payload.get("tool_calls"):
                msg["tool_calls"] = [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": c["arguments"]},
                    }
                    for c in row.tool_payload["tool_calls"]
                ]
            messages.append(msg)
        elif row.role == "tool":
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": (row.tool_payload or {}).get("tool_call_id", ""),
                    "content": row.content,
                }
            )
        else:
            messages.append({"role": row.role, "content": row.content})
    return messages


# ---------------------------------------------------------------------------
# Agent loop
# ---------------------------------------------------------------------------


async def run_chat(
    db: Session,
    message: str,
    conversation_id: str | None = None,
    driver=None,
) -> AsyncIterator[dict]:
    """Agentic chat: LLM -> execute tool calls -> feed results, until the model stops
    calling tools or MAX_TOOL_ROUNDS is hit. Yields SSE-ready event dicts."""
    conversation_id = conversation_id or str(uuid.uuid4())
    if driver is None:
        driver = get_driver()

    _save(db, conversation_id, "user", message)
    context: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    context += load_history(db, conversation_id)
    # Date goes in the LAST message (not the system prompt) to keep the prefix stable.
    context.append(
        {"role": "system", "content": f"Today's date is {date.today().isoformat()}."}
    )

    specs = tool_specs()
    try:
        for _round in range(MAX_TOOL_ROUNDS):
            final = None
            async for event in driver.stream(context, specs):
                if event["type"] == "delta":
                    yield {"type": "delta", "text": event["text"]}
                elif event["type"] == "message":
                    final = event
            if final is None:
                raise LLMError("provider stream ended without a message")

            tool_calls = final["tool_calls"]
            assistant_msg: dict = {"role": "assistant", "content": final["content"]}
            if final.get("raw") is not None:
                assistant_msg["_raw"] = final["raw"]
            if tool_calls:
                assistant_msg["tool_calls"] = [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {"name": c["name"], "arguments": c["arguments"]},
                    }
                    for c in tool_calls
                ]
            context.append(assistant_msg)
            _save(
                db,
                conversation_id,
                "assistant",
                final["content"],
                {"tool_calls": tool_calls} if tool_calls else None,
            )

            if not tool_calls:
                break

            for call in tool_calls:
                yield {"type": "tool", "name": call["name"]}
                result = await anyio.to_thread.run_sync(
                    execute_tool, db, call["name"], call["arguments"]
                )
                context.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": result}
                )
                _save(
                    db,
                    conversation_id,
                    "tool",
                    result,
                    {"tool_call_id": call["id"], "name": call["name"]},
                )
    except LLMRateLimitedError:
        yield {"type": "error", "message": RATE_LIMIT_MESSAGE}
        return
    except LLMError as exc:
        logger.warning("advisor LLM error: %s", exc)
        yield {"type": "error", "message": f"The AI provider returned an error: {exc}"}
        return

    yield {"type": "done", "conversation_id": conversation_id}
