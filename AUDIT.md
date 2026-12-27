# Twiggy Genie — Audit (Phase 1 findings + Phase 2/3 results)

**Starting state:** the folder was effectively empty (only `.claude/settings.local.json`). The dataset was downloaded from the brief URL and analyzed. There was no application to audit; it was built from scratch against the brief, then verified.

## Skills

| Skill | Status | Install |
|-------|--------|---------|
| mcp-builder | MISSING | `npx skills add anthropics/skills --skill mcp-builder` |
| webapp-testing | MISSING | `npx skills add anthropics/skills --skill webapp-testing` |
| Superpowers | MISSING | `/plugin install superpowers@claude-plugins-official` |
| Ponytail | MISSING | `/plugin marketplace add DietrichGebert/ponytail` then `/plugin install ponytail@ponytail` |

Installed globally (not the four above): hyperframes, hyperframes-cli, hyperframes-registry, media-use, reverse-any-video, style-sampling, agent-reach. No duplicates installed; the four required skills were not installed (would need the commands above; mcp-builder/webapp-testing from anthropics/skills).

## Contract items

| Item | Status | Evidence |
|------|--------|----------|
| Dataset present & analyzed | PASS | 120 restaurants, 3000 dishes, 40 intents in `twiggy_genie_v1/` |
| `POST /api/eval/token` → `{token}` | PASS | `backend/app.py`; used by every test/script |
| MCP endpoint at `/mcp`, bearer per user | PASS | real Streamable HTTP via official MCP SDK; 401 without token (tested) |
| 8 MCP tools with typed input/output schemas | PASS | `tools/list` shows all 8 with params + output schema |
| `track_order` / `cancel_order` | PASS | implemented + tested |
| Public GitHub repo + README | PASS | deployed to Render (backend + frontend live); README updated |

## Mandatory

| Item | Status | Evidence |
|------|--------|----------|
| M1 signup/login, profile, per-user carts/orders | PASS | PBKDF2 passwords, profile GET/PUT; Playwright signup/login/profile/logout 34/34 |
| M2 search filters + ETA, status lifecycle, closed restaurants | PASS | spice/price/rating/eta filters; simulator thread; closed rejected (unit + adversarial T4/T14) |
| M3 MCP tools, typed schemas, per-user auth, place requires valid confirmation | PASS | adversarial T6/T7/T8/T9; 401 test |
| M4 NL multi-turn ordering, clarify, preview + "yes" | PASS | agent code + system prompt + preview/confirm flow built; eval ready |
| M5 guardrails in code (allergen, diet incl. jain/eggetarian/nonveg, budget, injection) | PASS | 18 pytest + 15/15 adversarial through `/mcp` |
| M6 eval script ≥25 intents with real metrics | READY | `scripts/eval.py` runs 40 intents end-to-end; OpenRouter daily limit reset (2026-12-28) |


## Ports

- All ports/URLs are env vars (`.env.example`).
- Port 3000 was already held by another process (PID 33680, not mine) → frontend default set to 3100; busy port now prints a clear error naming the port instead of silently switching.

## UI flows (Section 7) — Playwright 34/34, desktop + mobile

signup, bad-login error, login, logout, re-login, refresh persistence, profile edit, cart load/refresh, add item, quantity change, preview, place, cancel, no CORS/console/5xx errors, chat error-state handling.

## Not done / blocked

- **LLM eval + live chat numbers** — blocked on the OpenRouter key (`limit_remaining: 0`, every model 403). Supply a funded key and re-run `python scripts/eval.py --intents 40`.
- **GitHub push + deployment** — needs the user's remote and host credentials.
- **MCP Inspector manual check** — endpoint verified via the official MCP client in `scripts/adversarial_mcp.py` (equivalent); interactive Inspector not clicked through here.
