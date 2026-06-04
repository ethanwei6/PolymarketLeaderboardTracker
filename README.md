# Polymarket Top Trader Intelligence

**Repository description:** A live Polymarket research system that surfaces top-trader position clusters, crowding risks, and holder-flow changes so interesting markets can be reviewed before any independent trade decision.

Polymarket Top Trader Intelligence is a full-stack research tool for turning public Polymarket leaderboard and position data into diligence candidates. The backend scrapes the configured top leaderboard slice, normalizes each trader's current holdings, filters out low-value or low-upside positions, and consolidates positions shared by multiple top traders. The frontend presents the resulting consensus board, trader drilldowns, and concentration warnings in a dashboard designed for fast market review.

This is not an auto-trading system or a copy-trading bot. The goal is to streamline research: find where strong traders are exposed, inspect whether the signal is broad or fragile, perform independent diligence, and then decide whether the market is worth entering. The project intentionally highlights whale concentration, contradictory positioning, underwater holders, and crowding unwind risk so the user does not become exit liquidity for stale or crowded trades.

## Why This Exists

Prediction markets expose useful information, but raw wallet-level data is hard to use directly. A single large holder can make a position look important, while a broad group of high-ranked traders may be a stronger signal. Even then, consensus is only a starting point. Top traders can be early, wrong, hedged elsewhere, or trying to exit. This project was built to answer three practical questions:

1. Which live Polymarket positions are held by many top-ranked traders?
2. Which consensus positions are broad and credible rather than dominated by one wallet?
3. Which markets deserve further independent diligence before risking capital?

## Highlights

- **Strict leaderboard ingestion:** tracks only the configured primary Polymarket leaderboard slice, such as top 500 overall/month/PNL traders.
- **Live position scraping:** fetches each tracked trader's current positions and prioritizes their highest-value holdings.
- **Consensus aggregation:** groups positions by market and outcome, then ranks by holder count, total current value, and internal quality signals.
- **Signal quality checks:** flags whale concentration, contradictory markets, underwater-holder clusters, and top-holder dominance.
- **Historical comparison:** stores timestamped snapshots and produces daily change reports with old/new holder, value, price, and flow fields.
- **Diligence-first workflow:** treats top-trader consensus as a source of leads, not as a trade instruction.
- **Full-stack interface:** includes a FastAPI backend, SQLite snapshot storage, and a React + TypeScript dashboard.
- **Automation-ready reports:** renders concise HTML/text email briefs from generated snapshot artifacts.

## Current Scope

- Top Polymarket traders from public leaderboard APIs
- Current open positions only
- Position-level value filter before aggregation
- Consensus threshold based on shared top-trader holders
- Local dashboard and local report generation
- No trade execution, custody, private account access, or blind mirroring

## Repository Layout

```text
apps/
  api/           FastAPI backend, scraper, aggregation, reports
  dashboard/     React + TypeScript dashboard
docs/            Architecture notes
```

## Backend Setup

```bash
cd apps/api
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip setuptools wheel
pip install -e .
uvicorn app.main:app --reload
```

The API will be available at [http://localhost:8000](http://localhost:8000). Swagger docs are available at [http://localhost:8000/docs](http://localhost:8000/docs).

Useful API routes:

- `GET /health`
- `GET /api/snapshot`
- `GET /api/traders`
- `GET /api/consensus`
- `POST /api/scan`
- `POST /api/reset`

## Configuration

The backend is configured through environment variables:

```bash
export LEADERBOARD_LIMIT=500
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

Default filtering behavior:

- `LEADERBOARD_LIMIT=500` scans only the configured top 500 leaderboard rows.
- Duplicate wallets inside the top leaderboard slice are deduplicated without pulling lower-ranked traders to backfill.
- `MIN_POSITION_CURRENT_VALUE=1000` removes small positions before consensus aggregation.
- `MIN_SHARED_HOLDERS=5` requires at least five tracked traders to hold the same market outcome.
- `MIN_POTENTIAL_RETURN_BPS=500` requires at least 5% remaining upside at the current price.
- `MAX_ACTIONABLE_PRICE_BPS=9500` removes near-certain positions above 95 cents.
- `MIN_ACTIONABLE_PRICE_BPS=100` removes near-zero positions below 1 cent.

On startup, the backend initializes local SQLite storage under `apps/api/data`, fetches the configured leaderboard slice, fetches a bounded current-position page for each tracked trader, and exposes the latest snapshot through the API.

## Enhanced Consensus Report

The enhanced report runs the live scrape, stores a timestamped snapshot, compares it with the newest prior snapshot, and produces a market brief with:

- action signals with old/new holder, value, price, and holder-flow fields
- fresh accumulation candidates
- distribution and crowding-unwind candidates
- manual-review flags for whale concentration or contradictory signals
- contradictory markets where multiple outcomes clear the holder threshold
- stable high-conviction watchlist entries

The report is intentionally structured as a review queue. A position appearing in the report means "look here," not "buy this." Manual-review and contradiction flags are first-class outputs because they identify cases where top-trader ownership may be misleading, crowded, or useful only after additional market-specific research.

Run the report:

```bash
cd apps/api
PYTHONPYCACHEPREFIX=/tmp/polymarket_pycache \
LEADERBOARD_LIMIT=500 \
MIN_SHARED_HOLDERS=5 \
MIN_POSITION_CURRENT_VALUE=1000 \
TARGET_SHARED_POSITIONS=50 \
.venv/bin/python scripts/enhanced_consensus_analysis.py
```

Generated artifacts:

- `apps/api/data/enhanced_consensus_snapshots/`
- `apps/api/data/enhanced_consensus_reports/`
- `apps/api/data/enhanced_consensus_reports/latest_report.md`

Render the email brief from the latest enhanced snapshot:

```bash
cd apps/api
PYTHONPYCACHEPREFIX=/tmp/polymarket_pycache .venv/bin/python scripts/enhanced_consensus_email.py
```

Email artifacts are written to `apps/api/data/enhanced_consensus_emails` as HTML and text fallbacks.

## Dashboard Setup

```bash
cd apps/dashboard
npm install
npm run dev
```

The dashboard expects the backend at `http://localhost:8000` by default. To override it:

```bash
export VITE_API_BASE_URL=http://localhost:8000
```

Then open the Vite URL printed in the terminal, typically [http://localhost:5173](http://localhost:5173).

## End-To-End Smoke Test

1. Start the backend and wait for startup to complete.
2. Visit [http://localhost:8000/api/snapshot](http://localhost:8000/api/snapshot) and confirm JSON loads.
3. Start the dashboard.
4. Open [http://localhost:5173](http://localhost:5173).
5. Confirm the dashboard shows overview metrics, consensus positions, trader drilldowns, and fetch warnings if any position requests failed.
6. Optionally trigger a rescan:

```bash
curl -X POST http://localhost:8000/api/scan
```

## Engineering Notes

- The scraper uses Polymarket's public APIs and does not require private credentials.
- Generated data, virtual environments, build artifacts, and dependency folders are ignored by git.
- The scanner favors transparent, auditable heuristics over opaque model output.
- The report intentionally separates broad consensus from whale-concentrated or contradictory signals so users do not blindly mirror crowded positions.
- The system is designed to reduce research friction, not outsource judgment. Every surfaced market still requires independent thesis work, liquidity review, resolution-rule checks, and downside analysis before any trade.

## Official Data Sources

- Polymarket leaderboard API: [docs](https://docs.polymarket.com/api-reference/core/get-trader-leaderboard-rankings)
- Polymarket current positions API: [docs](https://docs.polymarket.com/api-reference/core/get-current-positions-for-a-user)
- Polymarket leaderboard page: [polymarket.com/leaderboard](https://polymarket.com/leaderboard)
