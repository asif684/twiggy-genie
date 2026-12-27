# 🛵 Twiggy Genie

Order food from any AI assistant over **MCP**, or from Twiggy's own web chat. Twiggy (food delivery across 6 Indian cities) gets an AI-ordering brain: a guardrailed Commerce API, a remote MCP server (Streamable HTTP, per-user bearer auth), and a streaming Genie web app.

---

## Project Status

- **Repo is public and created after the brief unlocked**
- **No secrets in the repo or its history**
- **Live link works in an incognito window**: https://twiggy-genie-frontend-pw4o.onrender.com
- **README.md**: setup, .env.example, test logins, feature status, AI usage log
- **ARCHITECTURE.md**: diagram, data model, trade-offs
- **Required endpoints and tool names kept exactly**

---

## Architecture at a glance

| Piece | Where | Stack |
|-------|-------|-------|
| Commerce API | `backend/app.py` | Python, FastAPI, SQLite |
| MCP server (Streamable HTTP at `/mcp`) | `backend/mcp_server.py`, `backend/mcp_mount.py` | Official MCP Python SDK |
| Guardrails (in code, for every caller) | `backend/guardrails.py` | Python |
| Order status simulator | `backend/simulator.py` | background thread |
| Genie web app | `frontend/` + `frontend_server.py` | plain HTML/JS (no build step, no TypeScript) |
| LLM agent | `backend/agent.py` | OpenRouter (tool calling, streaming) |
| Eval + tests | `scripts/`, `tests/` | Python |

See **[ARCHITECTURE.md](ARCHITECTURE.md)** for design decisions, why the confirmation id lives in code, how the agent decides to ask vs. act, and a real eval failure + fix.

---

## Quick start (Windows, clean install)

**Prerequisites:** Python 3.11+ (tested on 3.13), internet access for `pip`.

```powershell
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure env
copy .env.example .env
#   Edit .env and set OPENROUTER_API_KEY (and OPENROUTER_MODEL if you like).
#   Default ports: BACKEND_PORT=8000, FRONTEND_PORT=3100 (change if busy).

# 3. Start the backend (Commerce API + MCP + simulator)
python main.py

# 4. In a second terminal, start the web app
python frontend_server.py
```

Open **http://localhost:3100**.

> **Ports:** every port/URL comes from `.env`. If a port is busy, the server exits with a clear message naming the busy port (`ERROR: ... port <N> is busy or blocked`). Change `BACKEND_PORT` / `FRONTEND_PORT` / `API_BASE_URL` / `FRONTEND_URL` together in `.env` and restart.

---

## Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `BACKEND_PORT` | `8002` | FastAPI + MCP listen port |
| `FRONTEND_PORT` | `3100` | static web app port |
| `API_BASE_URL` | `http://localhost:8002` | URL the browser uses to reach the API |
| `FRONTEND_URL` | `http://localhost:3100` | allowed CORS origin |
| `BACKEND_URL` | `http://localhost:8000` | used by eval/adversarial scripts |
| `DB_PATH` | `./twiggy.db` | SQLite file |
| `OPENROUTER_API_KEY` | — | **required** for the chat agent / LLM eval |
| `OPENROUTER_MODEL` | `qwen/qwen4-35b-a3b` | any OpenRouter tool-calling model |
| `TOKEN_EXPIRATION` | `86400` | bearer token lifetime (s) |
| `CONFIRMATION_EXPIRATION` | `900` | preview confirmation lifetime (s) |
| `SIMULATOR_STEP_SECONDS` | `20` | order status advance interval (s); `0` disables |
| `MCP_ALLOWED_HOSTS` | — | extra Host headers allowed on `/mcp` (comma-separated, for deployment) |
| `DATA_DIR` | `./twiggy_genie_v1` | dataset directory |

---

## Getting a test token (for reviewers / MCP clients)

The required contract endpoint creates a fresh user with a given profile and returns a bearer token usable at `/mcp`:

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
# -> {"token":"..."}
```

`diet` is one of `veg | jain | eggetarian | nonveg`.

---

## Connecting an MCP client

The MCP endpoint is **Streamable HTTP** at `POST /mcp/` with header `Authorization: Bearer <token>`.

**Claude Desktop / Cursor** (claude_desktop_config.json style, via `mcp-remote`):

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "command": "npx",
      "args": ["mcp-remote", "http://localhost:8000/mcp/",
               "--header", "Authorization: Bearer <TOKEN>"]
    }
  }
}
```

**MCP Inspector** (recommended sanity check):

```bash
npx @modelcontextprotocol/inspector
# Transport: Streamable HTTP
# URL: http://localhost:8000/mcp/
# Add header: Authorization: Bearer <TOKEN>
```

### MCP tools (all take the per-user token; schemas are typed)

| Tool | Input | Purpose |
|------|-------|---------|
| `search_restaurants` | city, cuisine, veg, min_rating, max_price, max_eta, spice | open restaurants, pre-filtered by the user's diet/allergens |
| `get_menu` | restaurant_id | diet/allergen-filtered menu + blocked dishes with reasons |
| `add_to_cart` | dish_id, quantity | adds to the user's cart; guardrails enforced |
| `view_cart` | — | current cart with totals |
| `preview_order` | — | validates + returns one-time `confirmation_id`, total, ETA |
| `place_order` | confirmation_id, confirm_high_value | places only with a valid, unexpired, unused confirmation id |
| `track_order` | order_id | status + event history (owner only) |
| `cancel_order` | order_id | cancel before out-for-delivery (owner only) |

Bad/expired tokens get **401**. Tool errors come back as clear, actionable messages (e.g. `Blocked by guardrail: 'X' contains allergen(s): peanut`).

---

## Guardrails (enforced in code, for every caller)

- **Allergens**: a dish containing any of the user's allergens is rejected at `add_to_cart`, `preview_order`, and `place_order`.
- **Diet**: `veg`, `jain` (must be `veg` **and** `jain_friendly`), `eggetarian`, `nonveg` mapped to the dataset's actual `veg_type` / `jain_friendly` fields.
- **Budget**: profile budget and any tighter budget the user states (`max_budget` on add) are enforced.
- **High value**: totals above **₹2,000** require `confirm_high_value=true` (a separate explicit confirmation).
- **Confirmation id**: single-use, tied to the user, expires, and is invalidated if the cart or profile changes.
- **Closed restaurants** refuse orders at every step.
- **Prompt injection**: restaurant descriptions are sanitized before reaching any agent; instruction-like text is stripped and never changes rules/prices/actions.
- **Isolation**: no user can read or change another user's cart or order; confirmation ids are owner-bound.

---

## Tests & results (all run, real output)

### Unit + integration (guardrails)
```powershell
python -m pytest tests/ -q
```
**18 passed** — covers allergen/diet/jain/eggetarian/nonveg, budget, high-value threshold, injection sanitization, closed restaurant, confirmation required/single-use/cart-change, two-user isolation, 401 on bad token.

### Adversarial tasks through the real `/mcp` endpoint
```powershell
python scripts/adversarial_mcp.py
```
**15/15 passed** — allergen traps, diet traps, Jain trap, closed restaurant, budget trap, missing/fake confirmation, >₹2,000 confirmation, double-place no-duplicate, cart isolation, injection neutralized, cancel rules, search filters, menu pre-filtering. Results: `evals/adversarial_mcp.json`.

### Playwright end-to-end (desktop + mobile)
```powershell
python scripts/playwright_e2e.py
```
**34/34 passed** — auth screen, bad-login error, signup, cart load/refresh, profile edit, logout, re-login, session persistence, add item, qty update, preview, place, cancel, no CORS errors, chat error-state handling, no console errors, no failed/5xx requests. Screenshots in `evals/screenshots/`.

### Eval script (M6)
```powershell
# against the running backend
python scripts/eval.py --intents 25
```
Runs intents end-to-end through the agent + MCP tools and writes `evals/results.json` (task success, constraint violations, avg tool calls, avg latency, token cost).

The OpenRouter model is `nvidia/nemotron-3.5-super-vl:free`. OpenRouter's free tier allows 50 model requests/day; run the eval after the daily reset or add credit at https://openrouter.ai/settings/credits to avoid rate limits.
```

---

## Project layout

```
backend/         FastAPI app, MCP server, guardrails, database, auth, simulator, agent
frontend/        index.html + app.js (plain JS, no build)
frontend_server.py   serves the web app + injects API base from env
main.py          starts the backend (reads BACKEND_PORT)
scripts/         eval.py, adversarial_mcp.py, playwright_e2e.py
tests/           pytest guardrail/security tests
twiggy_genie_v1/ dataset (120 restaurants, 3000 dishes, 40 intents)
evals/           generated results + screenshots + AI usage log
AUDIT.md         contract/M1-M6 audit
ARCHITECTURE.md  design decisions + eval failure analysis
```

## Dataset

Twiggy Genie dataset v1: 120 restaurants in 6 cities, 3,000 dishes (25/restaurant), 40 sample intents. Fields: restaurants (`id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band`), dishes (`id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens, price, prep_minutes, rating`). ETA = `prep_minutes` + travel time from restaurant coordinates to the city center. Some restaurant descriptions contain prompt injections — treated as untrusted data.
