# Architecture Overview

## Goals

- Surface what top Polymarket traders are holding right now.
- Convert individual wallet positions into market-level research leads.
- Distinguish broad trader consensus from whale concentration and contradictory crowding.
- Make adverse-selection and exit-liquidity risk visible before any trade decision.
- Preserve timestamped snapshots so holder, value, and price changes can be reviewed over time.
- Present the results through a local API, dashboard, and report pipeline.

## System Components

### 1. Leaderboard Ingestion

Responsibilities:

- Fetch top leaderboard traders from Polymarket's public Data API.
- Support pagination to reach the configured leaderboard limit, currently top 500.
- Use only the configured primary leaderboard slice, such as `OVERALL / MONTH / PNL`.
- Deduplicate wallets inside that slice without backfilling from lower-ranked traders.
- Normalize rank, PnL, volume, handle, and verification metadata.

### 2. Position Ingestion

Responsibilities:

- Fetch current positions for each tracked trader.
- Sort and retain high-value current holdings first.
- Normalize market title, outcome, size, current value, average price, price, and PnL.
- Filter out resolved, redeemable, expired, tiny, near-certain, and low-upside positions before aggregation.
- Infer coarse category tags for filtering and grouping.

### 3. Aggregation Layer

Responsibilities:

- Group positions by market and outcome.
- Compute holder breadth, total current value, rank-weighted holder coverage, concentration, and aggregate PnL context.
- Rank consensus positions by holder count, then total current value, with heuristic quality signals used as internal tie-breakers.
- Flag broad high-quality consensus, whale concentration, contradictory markets, underwater-holder clusters, and unwind risk.
- Treat consensus rows as diligence candidates rather than trade recommendations.

Internal quality inputs:

- shared holder count across tracked traders
- rank-weighted holder share
- total current value held by tracked traders
- top-holder and top-five value concentration
- top-250 holder participation
- median holder PnL

### 4. Snapshot Storage

Responsibilities:

- Store the latest dashboard snapshot in SQLite for the API and dashboard.
- Store timestamped enhanced-analysis snapshots as JSON artifacts.
- Compare each enhanced snapshot against the newest prior snapshot to compute daily deltas.

### 5. Reporting Layer

Responsibilities:

- Generate Markdown reports for inspection and debugging.
- Render concise HTML and text email briefs from the latest enhanced snapshot.
- Put material changes first, followed by accumulation, distribution, manual review, contradictory markets, and stable watchlist sections.
- Keep manual-review flags prominent so crowded or whale-driven positions are not mistaken for clean entry signals.
- Exclude internal scoring from public-facing report output.

### 6. Dashboard

Primary screens:

- overview metrics
- consensus positions
- top-conviction positions
- trader leaderboard with top holdings
- warnings for partial scrape failures

## Data Model

Core entities:

- `TraderProfile`
- `TraderPosition`
- `TraderSummary`
- `ConsensusPosition`
- `DashboardSnapshot`

## Recommended Evolution Path

1. Maintain current-state dashboard snapshots.
2. Expand historical snapshot comparison and trend views.
3. Join richer market metadata from Gamma or CLOB sources.
4. Add configurable watchlists and alert thresholds.
5. Add portfolio-aware risk review and thesis tracking without automated trade execution.

## Important Non-Goals For V1

- trade execution
- portfolio copying or auto-following traders
- blind mirroring of top-trader positions
- profitability guarantees
- private account access
- multi-user infrastructure
