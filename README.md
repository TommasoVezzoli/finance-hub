# Personal Finance Hub

Self-hosted dashboard that aggregates UniCredit, Hype, Trade Republic and PayPal into one place:
net worth (cash + investments + belongings − debts), categorized spending, and a live investments view.
All data stays on your machine; credentials are encrypted at rest.

![Dashboard](docs/screenshots/dashboard.png)

## Stack

- **Backend**: FastAPI + SQLAlchemy (SQLite), APScheduler for periodic syncs
- **Frontend**: React + TypeScript (Vite), Tailwind, Recharts, TanStack Query
- **Integrations**
  - UniCredit / Hype → [Enable Banking](https://enablebanking.com) (PSD2, free for personal use)
  - Trade Republic → unofficial [pytr](https://github.com/pytr-org/pytr) API (read-only) + CSV fallback
  - PayPal → CSV import (activity export)
  - Live prices → Yahoo Finance (yfinance), ISIN→ticker resolved automatically

| Transactions | Investments |
|---|---|
| ![Transactions](docs/screenshots/transactions.png) | ![Investments](docs/screenshots/investments.png) |

Screenshots show the built-in demo data (`scripts.seed_demo`), not real accounts.

## Quick start (dev)

```bash
# backend
cd backend
uv venv .venv && uv pip install -r requirements.txt --python .venv/bin/python
.venv/bin/python -m scripts.seed_demo        # optional: demo data to explore the UI
./run.sh                                     # https://localhost:3000 (TLS, see note below)

# frontend (second terminal)
cd frontend
npm install
npm run dev                                  # http://localhost:5173
```

Or with Docker: `docker compose up --build` → app at http://localhost:8080.

## Connecting real accounts

### UniCredit / Hype (PSD2 via Enable Banking)
1. Create a free account at [enablebanking.com](https://enablebanking.com) and register an
   **application** (*Restricted Production* — free for your own accounts). Enable Banking only
   accepts **https** redirect URLs; register
   `https://localhost:3000/api/enablebanking/callback`.
2. Download the application private key (`.pem`) into `backend/data/`, copy
   `backend/.env.example` to `backend/.env` and set `ENABLE_BANKING_APP_ID` and
   `ENABLE_BANKING_PRIVATE_KEY_PATH`.
3. The backend must therefore serve TLS on port 3000: `./run.sh` does this using the certs in
   `backend/data/certs/` (generate trusted localhost certs with
   [mkcert](https://github.com/FiloSottile/mkcert): `mkcert localhost 127.0.0.1 ::1`).
4. In the app: **Accounts → Connect a bank**, pick UniCredit or HYPE (both covered), approve
   in the bank's page/app. Consent lasts ~90 days; the Accounts page shows expiry and lets you
   reconnect.

As a fallback (e.g. consent expired while travelling), export *Lista movimenti* from the Hype app
and use **Import → Hype**.

### Trade Republic
**Accounts → Pair Trade Republic**, enter phone + PIN, confirm the 4-digit code. This uses the
unofficial API (same protocol as the TR web app), read-only; credentials are stored
Fernet-encrypted in the local database. If TR changes the protocol, fall back to
**Import → Trade Republic** with a pytr/app CSV export.

### PayPal
Create a manual "PayPal" wallet account, then download Activity → CSV from PayPal and use
**Import → PayPal** periodically. Currency-conversion double entries are filtered automatically.

## How it works

- **Dedup**: every transaction gets a stable hash (provider id when available, else
  account+date+amount+description+occurrence) — re-importing files or overlapping API syncs never
  duplicates data.
- **Categorization**: a rules engine (seeded with common Italian merchants) auto-categorizes on
  ingest; create your own rules from any transaction ("+ rule"), applied retroactively.
- **Net worth**: cash + investments + belongings − debts. Belongings can lose a yearly percentage
  of their value, debts can shrink with a monthly payment; both are estimates you can correct.
- **Income and spending** leave out transfers between your own accounts: opposite-amount pairs
  within 3 days, payments to someone with your name, and the transfer categories. In
  **Transactions → Analytics** you can correct a guess or exclude any transaction.
- **Snapshots**: daily per-account balance snapshots build the net-worth history chart
  (scheduler at 23:55 + after every sync).
- **Scheduler**: connected accounts re-sync every 6h (configurable via `SYNC_INTERVAL_HOURS`).

## Tests

```bash
cd backend && .venv/bin/python -m pytest tests -q
```

## AI Advisor

The **Advisor** page is a chat assistant that answers questions about your actual finances
("how is my portfolio doing?", "quanto ho speso in spesa il mese scorso?", "what's moving in the
market today?") by calling read-only tools over the service layer. It never places orders or
modifies data, and it frames analysis as educational considerations, not financial advice.

### Provider setup (free options first)

Set two variables in `backend/.env` and restart the backend:

```bash
ADVISOR_PROVIDER=groq        # default
ADVISOR_API_KEY=gsk_...
```

| Provider     | Free?                      | Get a key                          | Default model              |
|--------------|----------------------------|------------------------------------|----------------------------|
| `groq`       | ✅ generous free tier       | console.groq.com                   | `llama-3.3-70b-versatile`  |
| `gemini`     | ✅ free tier                | aistudio.google.com                | `gemini-2.5-flash`         |
| `mistral`    | ✅ free tier (La Plateforme)| console.mistral.ai                 | `mistral-large-latest`     |
| `ollama`     | ✅ local, no key needed     | ollama.com (run `ollama pull qwen3`) | `qwen3`                  |
| `openrouter` | some free models           | openrouter.ai                      | — set `ADVISOR_MODEL`      |
| `anthropic`  | paid                       | console.anthropic.com (`ANTHROPIC_API_KEY`) | `claude-opus-4-8` |

Optional overrides: `ADVISOR_MODEL` (any model the provider serves) and `ADVISOR_BASE_URL`
(custom OpenAI-compatible endpoint). The `anthropic` provider uses the official Anthropic SDK
and reads `ANTHROPIC_API_KEY` from the environment; all others share one OpenAI-compatible
driver, so switching is env-only — no code changes.

Notes:

- **Privacy**: tools send only aggregates and descriptions to the LLM — never IBANs, external
  account ids, or credentials. Free-tier providers may train on inputs; with `ollama` nothing
  leaves your machine.
- **Rate limits**: hitting a free-tier 429 shows a friendly "try again in a minute" message in
  the chat (the bank-connector philosophy applied to LLMs).
- Conversations are stored locally in the `advisor_messages` table and survive restarts.

## Security notes

- Servers bind to localhost by default (see `docker-compose.yml`).
- **Set a password** (sidebar, or More on a phone) to encrypt the whole database (SQLCipher), the credentials key and
  the Enable Banking private key. The readable originals are removed. The app then locks on every
  backend start and after 30 idle minutes; background syncs only run once it has been unlocked.
- The password cannot be recovered. To back up, stop the backend and copy `finance.enc.db` and
  `vault.json` together. Backups made before setting a password stay readable: delete them.
- Without a password, only bank/TR credentials are encrypted, and their key
  (`backend/data/.fernet.key`) sits next to the database.
- Not covered by the password: Trade Republic session cookies in `backend/data/tr/`.
- Requests from other websites and unknown host names are refused.
- None of this protects against someone who controls the computer while the app is unlocked.
- `backend/data/` and `.env` are gitignored; nothing leaves your machine except calls to
  Enable Banking, Trade Republic and Yahoo Finance.
- The Trade Republic integration is unofficial — use at your own risk; it only reads data.

## Licence

MIT, see [LICENSE](LICENSE).
