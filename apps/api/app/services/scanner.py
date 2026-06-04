from __future__ import annotations

import math
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

from app.connectors.polymarket import (
    PolymarketLeaderboardConnector,
    PolymarketPositionsConnector,
)
from app.core.config import settings
from app.models.domain import (
    ConsensusHolder,
    ConsensusPosition,
    DashboardSnapshot,
    DashboardStats,
    DataSource,
    ScanResponse,
    TraderPosition,
    TraderSummary,
)
from app.storage.repository import SnapshotRepository


class TraderIntelligenceService:
    def __init__(self, repository: SnapshotRepository) -> None:
        self.repository = repository
        self.leaderboard_connector = PolymarketLeaderboardConnector()
        self.positions_connector = PolymarketPositionsConnector()

    def run_scan(self) -> ScanResponse:
        snapshot = self._build_snapshot()
        self.repository.save_snapshot(snapshot)
        return ScanResponse(
            generated_at=snapshot.generated_at,
            tracked_traders=snapshot.stats.tracked_traders,
            total_positions=snapshot.stats.total_positions,
            consensus_positions=snapshot.stats.unique_consensus_positions,
            source=snapshot.source,
        )

    def latest_snapshot(self) -> DashboardSnapshot:
        snapshot = self.repository.load_snapshot()
        if snapshot is None:
            self.run_scan()
            snapshot = self.repository.load_snapshot()
        if snapshot is None:
            raise RuntimeError("Intelligence scan failed to produce a snapshot.")
        return snapshot

    def reset(self) -> ScanResponse:
        self.repository.reset()
        return self.run_scan()

    def _build_snapshot(self) -> DashboardSnapshot:
        return self._build_live_snapshot()

    def _build_live_snapshot(self) -> DashboardSnapshot:
        traders: list[Any] = []
        seen_wallets: set[str] = set()
        positions_by_wallet: dict[str, list[TraderPosition]] = {}
        fetch_errors: list[str] = []
        consensus_positions: list[ConsensusPosition] = []

        offset = 0
        batch_size = min(settings.leaderboard_batch_size, 50)
        target_trader_count = settings.leaderboard_limit

        while len(traders) < target_trader_count:
            page = self._fetch_candidate_trader_page(batch_size, offset)
            if not page:
                break

            remaining_slots = target_trader_count - len(traders)
            new_traders = [
                trader for trader in page if trader.proxy_wallet not in seen_wallets
            ][:remaining_slots]
            for trader in new_traders:
                seen_wallets.add(trader.proxy_wallet)

            batch_positions, batch_errors = self._fetch_positions(new_traders)
            positions_by_wallet.update(batch_positions)
            fetch_errors.extend(batch_errors)
            traders.extend(new_traders)

            consensus_positions = self._build_consensus_positions(
                traders, positions_by_wallet
            )
            scanned_base = len(traders) >= settings.leaderboard_limit
            if scanned_base:
                break

            offset += len(page)
            if len(page) < batch_size:
                break

        if not traders:
            raise RuntimeError("Leaderboard returned zero traders.")

        total_positions = sum(len(positions) for positions in positions_by_wallet.values())
        traders_with_positions = sum(1 for positions in positions_by_wallet.values() if positions)
        if traders_with_positions == 0:
            raise RuntimeError("Live leaderboard loaded, but zero trader positions were fetched.")

        total_current_value = sum(
            position.current_value
            for positions in positions_by_wallet.values()
            for position in positions
        )
        warnings: list[str] = []
        if fetch_errors:
            warnings.append(
                f"Failed to fetch positions for {len(fetch_errors)} of {len(traders)} traders."
            )
        if len(consensus_positions) < settings.target_shared_positions:
            warnings.append(
                f"Found {len(consensus_positions)} shared positions after scanning {len(traders)} traders."
            )

        return DashboardSnapshot(
            source=DataSource.LIVE,
            leaderboard=self.leaderboard_connector.config(),
            stats=DashboardStats(
                tracked_traders=len(traders),
                traders_with_positions=traders_with_positions,
                total_positions=total_positions,
                unique_consensus_positions=len(consensus_positions),
                total_current_value=total_current_value,
                average_positions_per_trader=total_positions / len(traders),
            ),
            traders=self._build_trader_summaries(traders, positions_by_wallet),
            consensus_positions=consensus_positions,
            warnings=warnings,
        )

    def _fetch_positions(
        self, traders: list[Any]
    ) -> tuple[dict[str, list[TraderPosition]], list[str]]:
        positions_by_wallet: dict[str, list[TraderPosition]] = {}
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=settings.concurrent_position_workers) as executor:
            future_to_wallet = {
                executor.submit(
                    self.positions_connector.fetch_for_user, trader.proxy_wallet
                ): trader.proxy_wallet
                for trader in traders
            }
            for future in as_completed(future_to_wallet):
                wallet = future_to_wallet[future]
                try:
                    positions_by_wallet[wallet] = future.result()
                except Exception as exc:
                    positions_by_wallet[wallet] = []
                    errors.append(f"{wallet}: {exc}")
        return positions_by_wallet, errors

    def _fetch_candidate_trader_page(self, batch_size: int, offset: int) -> list[Any]:
        candidates: list[Any] = []
        seen_wallets: set[str] = set()
        leaderboard_slices = [
            (settings.leaderboard_time_period, settings.leaderboard_order_by),
            ("ALL", "PNL"),
            ("WEEK", "PNL"),
        ]

        for time_period, order_by in leaderboard_slices:
            for trader in self.leaderboard_connector.fetch_page(
                batch_size,
                offset,
                time_period=time_period,
                order_by=order_by,
            ):
                if trader.proxy_wallet in seen_wallets:
                    continue
                seen_wallets.add(trader.proxy_wallet)
                candidates.append(trader)
                if len(candidates) >= batch_size:
                    return candidates
        return candidates

    def _build_trader_summaries(
        self, traders: list[Any], positions_by_wallet: dict[str, list[TraderPosition]]
    ) -> list[TraderSummary]:
        summaries: list[TraderSummary] = []
        for trader in traders:
            positions = self._actionable_positions(positions_by_wallet.get(trader.proxy_wallet, []))
            summaries.append(
                TraderSummary(
                    trader=trader,
                    open_position_count=len(positions),
                    total_current_value=sum(position.current_value for position in positions),
                    total_cash_pnl=sum(position.cash_pnl for position in positions),
                    top_positions=sorted(
                        positions, key=lambda position: position.current_value, reverse=True
                    )[:3],
                )
            )
        return summaries

    def _build_consensus_positions(
        self, traders: list[Any], positions_by_wallet: dict[str, list[TraderPosition]]
    ) -> list[ConsensusPosition]:
        trader_weight_map = self._trader_weight_map(traders)
        total_trader_weight = sum(trader_weight_map.values()) or 1.0
        grouped: dict[str, list[tuple[Any, TraderPosition]]] = defaultdict(list)

        for trader in traders:
            for position in self._actionable_positions(positions_by_wallet.get(trader.proxy_wallet, [])):
                grouped[f"{position.condition_id}:{position.outcome}"].append(
                    (trader, position)
                )

        total_traders = len(traders) or 1
        consensus_positions: list[ConsensusPosition] = []
        for position_key, entries in grouped.items():
            if len(entries) < settings.min_shared_holders:
                continue

            representative = entries[0][1]
            holder_count = len(entries)
            total_current_value = sum(position.current_value for _, position in entries)
            total_size = sum(position.size for _, position in entries)
            average_price = sum(position.average_price for _, position in entries) / holder_count
            average_percent_pnl = (
                sum(position.percent_pnl for _, position in entries) / holder_count
            )
            current_price = sum(position.current_price for _, position in entries) / holder_count
            potential_return = sum(position.potential_return for _, position in entries) / holder_count
            holder_ratio = holder_count / total_traders
            weighted_holder_score = sum(
                trader_weight_map.get(position.proxy_wallet, 0.0)
                for _, position in entries
            )
            top_trader_weight_share = weighted_holder_score / total_trader_weight
            smart_money_score = round(
                self._smart_money_score(
                    holder_ratio=holder_ratio,
                    top_trader_weight_share=top_trader_weight_share,
                    total_current_value=total_current_value,
                    average_price=average_price,
                    current_price=current_price,
                    potential_return=potential_return,
                    average_percent_pnl=average_percent_pnl,
                ),
                1,
            )
            holders = sorted(
                [
                    ConsensusHolder(
                        proxy_wallet=trader.proxy_wallet,
                        user_name=trader.user_name,
                        rank=trader.rank,
                        leaderboard_pnl=trader.pnl,
                        leaderboard_volume=trader.volume,
                        verified_badge=trader.verified_badge,
                        current_value=position.current_value,
                        size=position.size,
                        average_price=position.average_price,
                        current_price=position.current_price,
                        cash_pnl=position.cash_pnl,
                        percent_pnl=position.percent_pnl,
                    )
                    for trader, position in entries
                ],
                key=lambda holder: holder.current_value,
                reverse=True,
            )

            consensus_positions.append(
                ConsensusPosition(
                    id=position_key,
                    condition_id=representative.condition_id,
                    title=representative.title,
                    slug=representative.slug,
                    event_slug=representative.event_slug,
                    outcome=representative.outcome,
                    category=representative.category,
                    holder_count=holder_count,
                    holder_ratio=holder_ratio,
                    weighted_holder_score=round(weighted_holder_score, 3),
                    total_current_value=total_current_value,
                    total_size=total_size,
                    average_price=average_price,
                    current_price=current_price,
                    potential_return=potential_return,
                    average_percent_pnl=average_percent_pnl,
                    smart_money_score=smart_money_score,
                    top_trader_weight_share=round(top_trader_weight_share, 3),
                    sample_traders=[holder.user_name for holder in holders[:4]],
                    holders=holders,
                )
            )

        consensus_positions.sort(
            key=lambda position: (
                position.holder_count,
                position.total_current_value,
                position.smart_money_score,
            ),
            reverse=True,
        )
        return consensus_positions

    def _actionable_positions(self, positions: list[TraderPosition]) -> list[TraderPosition]:
        now = datetime.now(timezone.utc)
        min_price = settings.min_actionable_price_bps / 10000
        max_price = settings.max_actionable_price_bps / 10000
        min_potential_return = settings.min_potential_return_bps / 10000

        actionable: list[TraderPosition] = []
        for position in positions:
            if position.redeemable or position.mergeable:
                continue
            if position.end_date is not None:
                end_date = position.end_date
                if end_date.tzinfo is None:
                    end_date = end_date.replace(tzinfo=timezone.utc)
                if end_date <= now:
                    continue
            if position.current_value < settings.min_position_current_value:
                continue
            if position.current_price < min_price or position.current_price > max_price:
                continue
            if position.potential_return < min_potential_return:
                continue
            actionable.append(position)
        return actionable

    def _smart_money_score(
        self,
        holder_ratio: float,
        top_trader_weight_share: float,
        total_current_value: float,
        average_price: float,
        current_price: float,
        potential_return: float,
        average_percent_pnl: float,
    ) -> float:
        breadth_component = min(max(holder_ratio, 0.0), 1.0) ** 0.8
        quality_component = min(max(top_trader_weight_share, 0.0), 1.0) ** 0.9
        capital_component = min(math.log10(1.0 + max(total_current_value, 0.0)) / 6.0, 1.0)
        reference_price = max(average_price, 0.01)
        entry_edge_ratio = (average_price - current_price) / reference_price
        entry_edge_component = min(max((entry_edge_ratio / 0.25 + 1.0) / 2.0, 0.0), 1.0)
        upside_component = min(max(potential_return / 0.50, 0.0), 1.0)
        pnl_component = min(max((average_percent_pnl + 40.0) / 80.0, 0.0), 1.0)

        return 100.0 * (
            0.25 * breadth_component
            + 0.22 * quality_component
            + 0.18 * upside_component
            + 0.15 * capital_component
            + 0.12 * entry_edge_component
            + 0.08 * pnl_component
        )

    def _trader_weight_map(self, traders: list[Any]) -> dict[str, float]:
        trader_count = len(traders) or 1
        total_weight = sum((trader_count - index) for index in range(trader_count))
        weights: dict[str, float] = {}
        for index, trader in enumerate(traders):
            weights[trader.proxy_wallet] = (trader_count - index) / total_weight
        return weights
