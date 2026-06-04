# Polymarket Top Trader Intelligence

A Polymarket intelligence dashboard that tracks top leaderboard traders, aggregates their current positions, and surfaces the markets with the strongest smart-money consensus.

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


