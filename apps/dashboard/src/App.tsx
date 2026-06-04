import { useEffect, useState } from "react";

import { SectionCard } from "./components/SectionCard";
import type { SnapshotResponse } from "./data/mockData";

function formatPct(value: number, digits = 0) {
  return `${(value * 100).toFixed(digits)}%`;
}

function formatMoney(value: number) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

export default function App() {
  const [snapshot, setSnapshot] = useState<SnapshotResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function loadSnapshot() {
      try {
        setLoading(true);
        const response = await fetch(`${apiBaseUrl}/api/snapshot`);
        if (!response.ok) {
          throw new Error(`Snapshot request failed with status ${response.status}`);
        }
        const payload = (await response.json()) as SnapshotResponse;
        setSnapshot(payload);
        setError(null);
      } catch (fetchError) {
        const message =
          fetchError instanceof Error
            ? fetchError.message
            : "Unknown error while loading dashboard data.";
        setError(message);
      } finally {
        setLoading(false);
      }
    }

    loadSnapshot();
  }, []);

  const consensus = snapshot?.consensus_positions ?? [];
  const traders = snapshot?.traders ?? [];
  const topConsensus = consensus.slice(0, 6);
  const topCrowded = [...consensus]
    .sort((left, right) => right.holder_count - left.holder_count)
    .slice(0, 6);

  return (
    <div className="app-shell">
      <header className="hero">
        <div className="hero__content">
          <p className="eyebrow">Market Intelligence Project</p>
          <h1>Polymarket Top Trader Intelligence</h1>
          <p className="hero__lede">
            Track what the highest-ranked Polymarket traders are holding, aggregate
            their current positions into consensus signals, and surface crowded,
            high-conviction markets in one intuitive dashboard.
          </p>
        </div>
        <div className="hero__metrics">
          <div className="metric">
            <span>Tracked traders</span>
            <strong>{snapshot?.stats.tracked_traders ?? 0}</strong>
          </div>
          <div className="metric">
            <span>Consensus positions</span>
            <strong>{snapshot?.stats.unique_consensus_positions ?? 0}</strong>
          </div>
          <div className="metric">
            <span>Tracked value</span>
            <strong>{formatMoney(snapshot?.stats.total_current_value ?? 0)}</strong>
          </div>
        </div>
      </header>

      {loading ? <div className="status-banner">Loading backend snapshot...</div> : null}
      {error ? (
        <div className="status-banner status-banner--error">
          Failed to load backend data: {error}
        </div>
      ) : null}
      {snapshot?.warnings.map((warning) => (
        <div key={warning} className="status-banner">
          {warning}
        </div>
      ))}

      <main className="dashboard-grid">
        <SectionCard title="Smart Money Board" eyebrow="Highest Signal">
          <div className="stack">
            {topConsensus.map((position) => (
              <article key={position.id} className="opportunity-card">
                <div className="opportunity-card__topline">
                  <span className="pill pill--ready">{position.smart_money_score} score</span>
                  <span className="pill pill--muted">{position.category}</span>
                </div>
                <h3>
                  {position.title} <span className="highlight-outcome">{position.outcome}</span>
                </h3>
                <p>{position.sample_traders.join(", ")}</p>
                <div className="metric-row">
                  <div>
                    <span>Holders</span>
                    <strong>{position.holder_count}</strong>
                  </div>
                  <div>
                    <span>Current value</span>
                    <strong>{formatMoney(position.total_current_value)}</strong>
                  </div>
                  <div>
                    <span>Potential return</span>
                    <strong>{formatPct(position.potential_return, 1)}</strong>
                  </div>
                </div>
              </article>
            ))}
            {!loading && topConsensus.length === 0 ? (
              <div className="empty-state">No consensus positions returned by the API yet.</div>
            ) : null}
          </div>
        </SectionCard>

        <SectionCard title="Crowded Positions" eyebrow="Breadth First">
          <div className="stack">
            {topCrowded.map((position) => (
              <article key={position.id} className="match-card">
                <div className="match-card__header">
                  <div>
                    <h3>{position.title}</h3>
                    <p>{position.outcome}</p>
                  </div>
                  <strong>{formatPct(position.holder_ratio)}</strong>
                </div>
                <div className="venues">
                  <div>
                    <span className="venues__label">Holder count</span>
                    <p>
                      {position.holder_count} of {snapshot?.stats.tracked_traders ?? 0} traders
                    </p>
                  </div>
                  <div>
                    <span className="venues__label">Weighted holder share</span>
                    <p>{formatPct(position.top_trader_weight_share, 1)}</p>
                  </div>
                </div>
                <div className="warning-box">
                  <p>
                    Aggregate current value: {formatMoney(position.total_current_value)} ·
                    potential return {formatPct(position.potential_return, 1)}
                  </p>
                </div>
              </article>
            ))}
            {!loading && topCrowded.length === 0 ? (
              <div className="empty-state">No crowded positions are currently available.</div>
            ) : null}
          </div>
        </SectionCard>

        <SectionCard title="Leaderboard Traders" eyebrow="Who We Track">
          <div className="stack">
            {traders.slice(0, 8).map((summary) => (
              <article key={summary.trader.proxy_wallet} className="approval-card">
                <div className="match-card__header">
                  <div>
                    <h3>
                      #{summary.trader.rank} {summary.trader.user_name}
                    </h3>
                    <p>
                      PnL {formatMoney(summary.trader.pnl)} · Volume {formatMoney(summary.trader.volume)}
                    </p>
                  </div>
                  {summary.trader.verified_badge ? (
                    <span className="pill pill--ready">verified</span>
                  ) : null}
                </div>
                <div className="metric-row">
                  <div>
                    <span>Open positions</span>
                    <strong>{summary.open_position_count}</strong>
                  </div>
                  <div>
                    <span>Tracked value</span>
                    <strong>{formatMoney(summary.total_current_value)}</strong>
                  </div>
                  <div>
                    <span>Cash PnL</span>
                    <strong>{formatMoney(summary.total_cash_pnl)}</strong>
                  </div>
                </div>
                <div className="tags">
                  {summary.top_positions.map((position) => (
                    <span key={position.id} className="pill pill--muted">
                      {position.title} · {position.outcome}
                    </span>
                  ))}
                </div>
              </article>
            ))}
            {!loading && traders.length === 0 ? (
              <div className="empty-state">No leaderboard traders are currently available.</div>
            ) : null}
          </div>
        </SectionCard>

        <SectionCard title="Methodology" eyebrow="How To Read This">
          <div className="stack">
            <article className="position-card">
              <h3>Smart Money Score</h3>
              <p>
                A heuristic that combines breadth across tracked traders, rank-weighted holder
                share, and aggregate current value. Higher scores mean a position is held by
                more top-ranked traders with more dollars behind it.
              </p>
            </article>
            <article className="position-card">
              <h3>Current Configuration</h3>
              <div className="metric-row">
                <div>
                  <span>Leaderboard source</span>
                  <strong>{snapshot?.source ?? "unknown"}</strong>
                </div>
                <div>
                  <span>Time period</span>
                  <strong>{snapshot?.leaderboard.time_period ?? "-"}</strong>
                </div>
                <div>
                  <span>Ranking basis</span>
                  <strong>{snapshot?.leaderboard.order_by ?? "-"}</strong>
                </div>
              </div>
            </article>
            <article className="position-card">
              <h3>MVP Boundaries</h3>
              <p>
                This version tracks current positions only. The storage layer is already set up
                so we can add historical snapshots and changes in crowding later.
              </p>
            </article>
          </div>
        </SectionCard>
      </main>
    </div>
  );
}
