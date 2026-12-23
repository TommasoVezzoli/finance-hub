# GOAL: Build the AI Investment Advisor for Finance Hub

Build a chat-based investment advisor into this repo (FastAPI backend in `backend/`, React+TS frontend in `frontend/`). The advisor answers questions about the user's actual finances ("how is my portfolio doing?", "where did my money go last month?", "is my allocation too concentrated?", "what's moving in the market today?") by calling read-only tools over the existing service layer, and gives analysis/ideas with clear not-financial-advice framing. It must run **end-to-end on a free LLM provider** (Groq free tier by default), be provider-swappable via env vars, and never place orders or modify data.

## Definition of done (acceptance criteria)

1. `POST /api/advisor/chat` accepts `{conversation_id?, message}` and streams the reply via SSE; the model can call the tools below in an agentic loop (max 8 tool rounds) and the stream surfaces tool-call activity events so the UI can show "checking your portfolio…".
2. A new **Advisor** page in the frontend sidebar: chat UI with streamed responses, visible tool-activity chips, a persistent disclaimer banner ("Educational analysis, not financial advice"), and conversation history for the session.
3. Works with `ADVISOR_PROVIDER=groq` and a free Groq API key out of the box; switching to `gemini`, `mistral`, `ollama`, `openrouter`, or `anthropic` requires only env-var changes, no code changes.
4. `pytest` passes, including new tests that run the agent loop against a **mocked LLM** (no network): tool dispatch, max-iteration cap, malformed-tool-args handling, and the chat endpoint contract.
5. Existing functionality untouched: all current tests still pass; no schema changes to existing tables.
6. README gains an "AI Advisor" section documenting provider setup (free options first).

## Architecture (follow this; reuse, don't duplicate)

### LLM provider layer — `backend/app/services/llm.py`
- One **OpenAI-compatible chat-completions driver** (httpx, streaming, `tools`/`tool_calls` support). This single driver covers Groq, Gemini (OpenAI-compat endpoint), Mistral, OpenRouter, and Ollama — they all expose OpenAI-compatible APIs. Base URLs resolved from provider name:
  - `groq` → `https://api.groq.com/openai/v1`, default model `llama-3.3-70b-versatile`
  - `gemini` → `https://generativelanguage.googleapis.com/v1beta/openai`, default model `gemini-2.5-flash`
  - `mistral` → `https://api.mistral.ai/v1`, default model `mistral-large-latest`
  - `openrouter` → `https://openrouter.ai/api/v1` (model must be set explicitly)
  - `ollama` → `http://localhost:11434/v1`, default model `qwen3` (no API key needed)
- A **separate Anthropic driver** using the official `anthropic` Python SDK (NOT the OpenAI-compatible path): `client.messages.stream(...)` with `model="claude-opus-4-8"`, `thinking={"type": "adaptive"}`, native `tools` + manual tool loop (check `stop_reason == "tool_use"`, append `response.content`, return `tool_result` blocks). Do not pass `temperature`/`top_p` to this driver.
- Config in `app/config.py` (pydantic-settings, same pattern as Enable Banking vars): `advisor_provider` (default `groq`), `advisor_model` (optional override), `advisor_api_key`, `advisor_base_url` (optional override). `ANTHROPIC_API_KEY` read by the SDK itself.
- Handle rate limits (HTTP 429) by surfacing a friendly message in the chat ("The free tier limit was hit, try again in a minute") — same philosophy as the bank connectors' `RateLimitedError`.

### Advisor agent — `backend/app/services/advisor.py`
- Tool registry: each tool = name, description (prescriptive about WHEN to call it), JSON schema, and a callable taking a SQLAlchemy `Session`. Reuse the existing service layer — do not reimplement queries:
  - `get_net_worth_summary()` → `app.services.networth.summary` (+ `history(days)` for the trend)
  - `get_positions()` → same data as `/api/investments/positions` (extract the row-building into a service function if needed so API and tool share it)
  - `get_spending_by_category(month)` and `get_monthly_cashflow(months)` → reuse the dashboard query logic (extract into `app/services/` functions shared with the routers)
  - `search_transactions(query?, category?, date_from?, date_to?, limit<=50)` → read-only transaction search
  - `get_quote(tickers: list[str])` → `app.services.market.fetch_quotes`
  - `get_price_history(ticker, period: "1mo"|"3mo"|"1y"|"5y")` → yfinance `Ticker.history`, return closing prices downsampled to ≤60 points
  - `get_market_overview()` → quotes + day change for a fixed index set (^GSPC, ^STOXX50E, FTSEMIB.MI, ^IXIC, BTC-EUR, EURUSD=X)
  - `get_instrument_news(ticker, limit<=5)` → yfinance news titles+links (best-effort, empty list on failure)
- Agent loop: system prompt → user message → loop (LLM → execute tool calls → feed results) until no tool calls or 8 iterations. Tool results serialized as compact JSON; tool errors returned as `{"error": ...}` so the model can recover.
- System prompt (keep in code, frozen string): the advisor is part of a personal finance app; today's date is injected as the LAST message, not in the system prompt; EUR base currency; portfolio data comes from tools (never invent numbers); cite which data it used; always include practical caveats; **never recommend specific buy/sell actions as instructions — frame as considerations**; respond in the user's language (Italian or English).
- Conversation state: new `advisor_messages` table (id, conversation_id, role, content, tool_payload JSON, created_at) so history survives restarts; cap context sent to the LLM at the last ~20 messages.
- **Privacy guard**: tools return aggregates and descriptions only — never `external_id`s, IBANs, or connection credentials. Add a comment noting that free-tier providers may train on inputs, which is why raw identifiers stay out of prompts.

### API — `backend/app/api/advisor.py`
- `POST /api/advisor/chat` → SSE stream of events: `{"type":"tool", "name":...}`, `{"type":"delta","text":...}`, `{"type":"done","conversation_id":...}`, `{"type":"error","message":...}`.
- `GET /api/advisor/conversations/{id}` → message history; `GET /api/advisor/status` → configured provider/model + whether an API key is present (so the UI can show setup instructions when unconfigured).

### Frontend — `frontend/src/pages/Advisor.tsx`
- Follow the existing page conventions (Tailwind, TanStack Query, `src/api.ts` helpers; add an SSE helper with `fetch` + ReadableStream since the existing helpers are JSON-only).
- Chat layout: message list (user right / advisor left), markdown-ish rendering (paragraphs + bold + lists are enough — no heavy markdown dep), tool-activity chips while tools run, input box with Enter-to-send, "new conversation" button.
- If `/api/advisor/status` reports no key configured: render a setup card pointing to the README instead of the chat box.
- Add the page to the sidebar in `App.tsx` with a 🤖 icon. Disclaimer banner always visible.

## Constraints
- Read-only: the advisor must have no tool that mutates the database or calls broker/bank write endpoints.
- Don't add heavy dependencies: `httpx` (already present) for the OpenAI-compatible driver; `anthropic` goes in requirements.txt for the optional Claude path; no LangChain or similar frameworks.
- Keep the dedup/categorization/sync code paths untouched.
- Tests must not hit the network: drive the agent loop with a fake driver that returns scripted tool calls.
- Run backend tests with `backend/.venv/bin/python -m pytest backend/tests -q` and type-check the frontend with `cd frontend && npx tsc -b`.

## Verification (do this before declaring done)
1. All tests green; frontend builds.
2. Manual smoke with `ADVISOR_PROVIDER=groq` + key (in `backend/.env`): start `backend/run.sh`, ask "How is my portfolio doing?" and verify the model calls `get_positions`/`get_quote` and the answer cites real numbers from the DB.
3. Ask "quanto ho speso in spesa il mese scorso?" and verify Italian response with data from `get_spending_by_category`.
4. Verify 429 from the provider produces the friendly rate-limit chat message, not a stack trace.
5. Verify with no key configured the Advisor page shows the setup card and the backend returns a clear error rather than crashing.
