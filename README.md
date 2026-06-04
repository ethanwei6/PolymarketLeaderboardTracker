# Polymarket Top Trader Intelligence

A Polymarket intelligence dashboard that tracks top leaderboard traders, aggregates their current positions, and surfaces the markets with the strongest smart-money consensus.

This repository is intentionally built as a recruiting-quality data product:

- official Polymarket leaderboard ingestion
- official Polymarket current positions ingestion
- concurrent top-trader scraping pipeline
- position consensus and concentration scoring
- adjustable top-trader coverage
- intuitive UI for crowded and high-conviction markets

The current version is a runnable local MVP with:

- a FastAPI backend that fetches the top leaderboard traders and their positions
- SQLite snapshot persistence designed to expand to historical tracking later
- a React + TypeScript dashboard for consensus positions and trader drilldowns
- live-only data path so the dashboard never shows synthetic positions

## Product Thesis

The system is designed to answer:

1. Which current Polymarket positions are held by many of the top PnL traders?
2. Which positions are backed by breadth and by high-ranked traders, not just a single whale?
3. How can those signals be summarized into an intuitive decision-support dashboard?

## MVP Scope

- Top 500 traders by Polymarket leaderboard PnL
- Current positions only
- Live fetch from official public Polymarket APIs
- Aggregated consensus, concentration, and smart-money ranking metrics
- UI optimized for market discovery, not trade execution

## Repository Layout

```text
apps/
  api/           FastAPI backend
  dashboard/     React dashboard
docs/            Architecture notes
```

## Running The Backend

```bash
cd /Users/ethanwei/Documents/Codex/2026-04-19-i-want-to-create-a-arbitrage/apps/api
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
pip install -e .
uvicorn app.main:app --reload
```

Optional backend configuration:

```bash
export LEADERBOARD_LIMIT=500
export MAX_LEADERBOARD_SCAN=500
export TARGET_SHARED_POSITIONS=25
export MIN_SHARED_HOLDERS=5
export POSITION_LIMIT_PER_TRADER=100
export MIN_POTENTIAL_RETURN_BPS=500
export MIN_POSITION_CURRENT_VALUE=1000
export MIN_ACTIONABLE_PRICE_BPS=100
export MAX_ACTIONABLE_PRICE_BPS=9500
export LEADERBOARD_TIME_PERIOD=MONTH
export LEADERBOARD_ORDER_BY=PNL
export LEADERBOARD_CATEGORY=OVERALL
```

The API will be available at [http://localhost:8000](http://localhost:8000) and Swagger docs at [http://localhost:8000/docs](http://localhost:8000/docs).

On startup, the backend will:

- initialize the local SQLite database in `data/arb_research.db`
- fetch leaderboard traders and current positions from Polymarket when available
- scan additional leaderboard pages, up to `MAX_LEADERBOARD_SCAN`, if it needs more shared positions
- fetch a bounded top-current-position page per trader so one huge wallet cannot stall the scan
- exclude resolved, redeemable, expired, near-certain, tiny, and low-upside positions from the consensus board
- expose the latest snapshot via `/api/snapshot`

Actionable position filters:

- `MIN_POTENTIAL_RETURN_BPS=500` means the market must have at least 5% remaining upside at the current price.
- `MAX_ACTIONABLE_PRICE_BPS=9500` removes positions priced above 95 cents.
- `MIN_ACTIONABLE_PRICE_BPS=100` removes near-zero/dead markets below 1 cent.
- `MIN_POSITION_CURRENT_VALUE=1000` removes small positions before consensus aggregation.
- `MIN_SHARED_HOLDERS=5` requires at least five tracked traders to hold the same outcome.

Useful API routes:

- `GET /health`
- `GET /api/snapshot`
- `GET /api/traders`
- `GET /api/consensus`
- `POST /api/scan`
- `POST /api/reset`

## Running The Dashboard

```bash
cd /Users/ethanwei/Documents/Codex/2026-04-19-i-want-to-create-a-arbitrage/apps/dashboard
npm install
npm run dev
```

The dashboard expects the backend at `http://localhost:8000` by default. If needed, set:

```bash
export VITE_API_BASE_URL=http://localhost:8000
```

Then open the Vite URL printed in the terminal, typically [http://localhost:5173](http://localhost:5173).

## End-To-End Smoke Test

1. Start the backend and wait for `Application startup complete`.
2. Visit [http://localhost:8000/api/snapshot](http://localhost:8000/api/snapshot) and confirm JSON loads.
3. Start the dashboard.
4. Open [http://localhost:5173](http://localhost:5173).
5. Confirm the UI shows:
   - top-level market intelligence stats
   - consensus positions
   - top-conviction positions
   - leaderboard traders and their largest holdings
   - warnings if some trader position fetches failed
6. Optionally trigger a rescan:

```bash
curl -X POST http://localhost:8000/api/scan
```

7. Refresh the dashboard.

## Suggested Next Steps

1. Persist per-trader and per-position history for daily snapshots.
2. Add filters by category, market end date, verified traders, and min holder count.
3. Enrich positions with event metadata from the Gamma API.
4. Add deltas to show which positions are becoming more or less crowded over time.
5. Add saved watchlists and alerts for markets crossing consensus thresholds.

## Resume Framing

This project is strongest when described as:

> Built a Polymarket trader-intelligence platform that scraped official public leaderboard and position data, aggregated top-trader holdings into consensus signals, and surfaced crowded/high-conviction markets through an interactive dashboard.

## Official Data Sources

The MVP is built around Polymarket’s public APIs:

- leaderboard: [docs](https://docs.polymarket.com/api-reference/core/get-trader-leaderboard-rankings)
- current positions: [docs](https://docs.polymarket.com/api-reference/core/get-current-positions-for-a-user)
- leaderboard page: [polymarket.com/leaderboard](https://polymarket.com/leaderboard)
