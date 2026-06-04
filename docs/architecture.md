# Architecture Overview

## Goals

- surface what top Polymarket traders are holding right now
- convert many individual wallets into intuitive market-level signals
- keep the MVP current-state only, while leaving clean seams for historical snapshots later
- present the information in a recruiting-quality UI

## System Components

### 1. Leaderboard Ingestion

Responsibilities:

- fetch top leaderboard traders from Polymarket’s public Data API
- support pagination to reach the top 100 because the API caps `limit` at 50 per request
- normalize rank, pnl, volume, handle, and verification metadata

### 2. Position Ingestion

Responsibilities:

- fetch current positions for each tracked trader
- normalize market title, outcome, size, current value, average price, and PnL
- infer coarse category tags for filtering and grouping

### 3. Aggregation Layer

Responsibilities:

- group positions by `condition_id + outcome`
- compute holder breadth, weighted holder coverage, total current value, and average PnL
- rank positions by a heuristic smart-money score

Current score inputs:

- holder ratio across tracked traders
- rank-weighted holder share
- total current value held by tracked traders

### 4. Snapshot Storage

Responsibilities:

- store the latest dashboard snapshot in SQLite
- keep the storage boundary compatible with future historical snapshots

### 5. Dashboard

Primary screens:

- overview metrics
- consensus positions
- highest smart-money score positions
- trader leaderboard with top holdings

## Data Model

Core entities:

- `TraderProfile`
- `TraderPosition`
- `TraderSummary`
- `ConsensusPosition`
- `DashboardSnapshot`

## Recommended Evolution Path

1. current-state snapshots only
2. scheduled historical snapshots
3. position-change deltas over time
4. richer market metadata joins from Gamma API
5. alerts and watchlists

## Important Non-Goals For V1

- trade execution
- portfolio copying or auto-following traders
- profitability guarantees
- multi-user infrastructure
