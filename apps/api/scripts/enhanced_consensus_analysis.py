from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from pathlib import Path
from statistics import median
from typing import Any, Optional

from app.core.config import settings
from app.services.scanner import TraderIntelligenceService
from app.storage.repository import SnapshotRepository


DEFAULT_HISTORY_DIR = Path("data/enhanced_consensus_snapshots")
DEFAULT_DAILY_HISTORY_DIR = Path("data/daily_consensus_snapshots")
DEFAULT_DATABASE_PATH = Path("data/enhanced_consensus_analysis.db")
DEFAULT_REPORT_DIR = Path("data/enhanced_consensus_reports")

ACTION_VALUE_DELTA = 25_000.0
ACTION_VALUE_RATIO = 0.25
ACTION_HOLDER_DELTA = 2
ACTION_FLOW_NOTIONAL = 10_000.0
HOLDER_SIZE_DELTA_RATIO = 0.05
MAX_HOLDER_NAMES = 5


@dataclass(frozen=True)
class PriorSnapshot:
    path: Path
    payload: dict[str, Any]
    source: str
    generated_at: datetime


@dataclass
class HolderFlow:
    available: bool
    reason: str = ""
    new_holders: list[dict[str, Any]] = field(default_factory=list)
    exited_holders: list[dict[str, Any]] = field(default_factory=list)
    increased_holders: list[dict[str, Any]] = field(default_factory=list)
    decreased_holders: list[dict[str, Any]] = field(default_factory=list)
    added_value: float = 0.0
    exited_value: float = 0.0
    increased_notional: float = 0.0
    decreased_notional: float = 0.0
    continuing_value_delta: float = 0.0

    @property
    def net_flow_notional(self) -> float:
        return (
            self.added_value
            + self.increased_notional
            - self.exited_value
            - self.decreased_notional
        )


@dataclass
class Change:
    kind: str
    position: dict[str, Any]
    previous: Optional[dict[str, Any]]
    reasons: list[str]
    holder_delta: int = 0
    value_delta: float = 0.0
    price_delta: float = 0.0
    holder_flow: HolderFlow = field(default_factory=lambda: HolderFlow(False))


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Run an experimental Polymarket consensus analysis with holder flow, "
            "trader-quality labels, contradictory exposure checks, and action buckets."
        )
    )
    parser.add_argument("--history-dir", type=Path, default=DEFAULT_HISTORY_DIR)
    parser.add_argument("--daily-history-dir", type=Path, default=DEFAULT_DAILY_HISTORY_DIR)
    parser.add_argument("--database-path", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR)
    parser.add_argument(
        "--snapshot-id",
        default=None,
        help="Optional filename stem for the saved enhanced snapshot.",
    )
    parser.add_argument(
        "--no-daily-fallback",
        action="store_true",
        help="Compare only with prior enhanced snapshots, not older daily monitor snapshots.",
    )
    args = parser.parse_args()

    args.history_dir.mkdir(parents=True, exist_ok=True)
    repository = SnapshotRepository(str(args.database_path))
    repository.initialize()
    service = TraderIntelligenceService(repository)
    service.run_scan()
    snapshot = repository.load_snapshot()
    if snapshot is None:
        raise RuntimeError("Scanner completed without saving a snapshot.")

    current_payload = {
        "generated_at": snapshot.generated_at.isoformat(),
        "stats": snapshot.stats.model_dump(mode="json"),
        "warnings": snapshot.warnings,
        "leaderboard": snapshot.leaderboard.model_dump(mode="json"),
        "consensus_positions": [
            position.model_dump(mode="json") for position in snapshot.consensus_positions
        ],
    }
    generated_at = ensure_utc(snapshot.generated_at)
    snapshot_id = args.snapshot_id or generated_at.strftime("%Y-%m-%dT%H-%M-%SZ")
    current_path = args.history_dir / f"{snapshot_id}.json"
    prior = latest_prior_snapshot(
        history_dir=args.history_dir,
        daily_history_dir=None if args.no_daily_fallback else args.daily_history_dir,
        current_path=current_path,
        current_generated_at=generated_at,
    )

    current_path.write_text(json.dumps(current_payload, indent=2), encoding="utf-8")
    report_path = args.report_dir / f"{snapshot_id}.md"

    prior_payload = prior.payload if prior is not None else None
    changes = compare_snapshots(current_payload, prior_payload)
    quality_by_id = {
        position["id"]: trader_quality(position)
        for position in current_payload.get("consensus_positions", [])
    }
    contradiction_groups = contradictory_groups_for(current_payload)
    contradictory_ids = {
        position["id"]
        for group in contradiction_groups
        for position in group["positions"]
    }
    action_queue = build_action_queue(
        current_payload=current_payload,
        changes=changes,
        quality_by_id=quality_by_id,
        contradictory_ids=contradictory_ids,
    )

    report = render_report(
        current_payload=current_payload,
        prior=prior,
        changes=changes,
        quality_by_id=quality_by_id,
        contradiction_groups=contradiction_groups,
        contradictory_ids=contradictory_ids,
        action_queue=action_queue,
        current_path=current_path,
        report_path=report_path,
    )
    args.report_dir.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    (args.report_dir / "latest_report.md").write_text(report, encoding="utf-8")
    print(report)


def latest_prior_snapshot(
    history_dir: Path,
    daily_history_dir: Optional[Path],
    current_path: Path,
    current_generated_at: datetime,
) -> Optional[PriorSnapshot]:
    candidates: list[PriorSnapshot] = []
    for source, directory in candidate_directories(history_dir, daily_history_dir):
        if not directory.exists():
            continue
        for path in directory.glob("*.json"):
            if path.resolve() == current_path.resolve():
                continue
            payload = load_json_or_none(path)
            if payload is None:
                continue
            generated_at = payload_generated_at(payload) or path_generated_at(path)
            if generated_at is None:
                continue
            if generated_at < current_generated_at:
                candidates.append(
                    PriorSnapshot(
                        path=path,
                        payload=payload,
                        source=source,
                        generated_at=generated_at,
                    )
                )
    candidates.sort(key=lambda item: (item.generated_at, str(item.path)))
    return candidates[-1] if candidates else None


def candidate_directories(
    history_dir: Path, daily_history_dir: Optional[Path]
) -> list[tuple[str, Path]]:
    directories = [("enhanced", history_dir)]
    if daily_history_dir is not None:
        directories.append(("daily", daily_history_dir))
    return directories


def load_json_or_none(path: Path) -> Optional[dict[str, Any]]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def payload_generated_at(payload: dict[str, Any]) -> Optional[datetime]:
    value = payload.get("generated_at")
    if not isinstance(value, str):
        return None
    return parse_datetime(value)


def path_generated_at(path: Path) -> Optional[datetime]:
    match = re.match(
        r"(?P<date>\d{4}-\d{2}-\d{2})(?:T(?P<hour>\d{2})-(?P<minute>\d{2})-(?P<second>\d{2})Z)?",
        path.stem,
    )
    if match is None:
        return None
    parsed_date = date.fromisoformat(match.group("date"))
    if match.group("hour") is None:
        return datetime.combine(parsed_date, time.max, tzinfo=timezone.utc)
    return datetime(
        parsed_date.year,
        parsed_date.month,
        parsed_date.day,
        int(match.group("hour")),
        int(match.group("minute")),
        int(match.group("second")),
        tzinfo=timezone.utc,
    )


def parse_datetime(value: str) -> Optional[datetime]:
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return ensure_utc(parsed)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def compare_snapshots(
    current_payload: dict[str, Any], prior_payload: Optional[dict[str, Any]]
) -> list[Change]:
    current_positions = current_payload.get("consensus_positions", [])
    if prior_payload is None:
        return [
            Change(
                kind="baseline",
                position=position,
                previous=None,
                reasons=["No prior snapshot was available; this run establishes the enhanced baseline."],
                holder_flow=HolderFlow(
                    False,
                    reason="Baseline run has no previous holder-level snapshot.",
                ),
            )
            for position in current_positions[:10]
        ]

    prior_by_id = {
        position["id"]: position
        for position in prior_payload.get("consensus_positions", [])
    }
    current_by_id = {position["id"]: position for position in current_positions}
    changes: list[Change] = []

    for position_id, position in current_by_id.items():
        previous = prior_by_id.get(position_id)
        if previous is None:
            changes.append(
                Change(
                    kind="new",
                    position=position,
                    previous=None,
                    reasons=[
                        f"New consensus position with {position['holder_count']} holders",
                        f"value ${position['total_current_value']:,.0f}",
                    ],
                    holder_flow=HolderFlow(
                        False,
                        reason="No prior version of this position exists.",
                    ),
                )
            )
            continue

        holder_delta = int(position["holder_count"]) - int(previous["holder_count"])
        value_delta = float(position["total_current_value"]) - float(
            previous["total_current_value"]
        )
        price_delta = float(position["current_price"]) - float(previous["current_price"])
        holder_flow = compute_holder_flow(position, previous)
        reasons = changed_reasons(
            current=position,
            previous=previous,
            holder_delta=holder_delta,
            value_delta=value_delta,
            price_delta=price_delta,
            holder_flow=holder_flow,
        )
        if reasons:
            changes.append(
                Change(
                    kind="changed",
                    position=position,
                    previous=previous,
                    reasons=reasons,
                    holder_delta=holder_delta,
                    value_delta=value_delta,
                    price_delta=price_delta,
                    holder_flow=holder_flow,
                )
            )

    for position_id, previous in prior_by_id.items():
        if position_id in current_by_id:
            continue
        changes.append(
            Change(
                kind="removed",
                position=previous,
                previous=previous,
                reasons=["Dropped below the current consensus threshold or left the scan."],
                holder_delta=-int(previous.get("holder_count", 0)),
                value_delta=-float(previous.get("total_current_value", 0.0)),
                price_delta=0.0,
                holder_flow=HolderFlow(False, reason="Position is absent in current snapshot."),
            )
        )

    changes.sort(key=change_sort_key, reverse=True)
    return changes


def changed_reasons(
    current: dict[str, Any],
    previous: dict[str, Any],
    holder_delta: int,
    value_delta: float,
    price_delta: float,
    holder_flow: HolderFlow,
) -> list[str]:
    reasons: list[str] = []
    previous_holders = max(int(previous["holder_count"]), 1)
    previous_value = max(float(previous["total_current_value"]), 1.0)
    holder_ratio = abs(holder_delta) / previous_holders
    value_ratio = abs(value_delta) / previous_value

    if abs(holder_delta) >= ACTION_HOLDER_DELTA or holder_ratio >= ACTION_VALUE_RATIO:
        reasons.append(f"holders {signed_int(holder_delta)} to {current['holder_count']}")
    if abs(value_delta) >= ACTION_VALUE_DELTA or value_ratio >= ACTION_VALUE_RATIO:
        reasons.append(f"value {signed(value_delta, prefix='$')}")
    if abs(price_delta) >= 0.05:
        reasons.append(f"price {signed(price_delta)} to {float(current['current_price']):.3f}")
    if holder_flow.available:
        if holder_flow.new_holders:
            reasons.append(f"{len(holder_flow.new_holders)} new holders")
        if holder_flow.exited_holders:
            reasons.append(f"{len(holder_flow.exited_holders)} exited holders")
        if abs(holder_flow.net_flow_notional) >= ACTION_FLOW_NOTIONAL:
            reasons.append(
                "net holder-flow notional "
                f"{signed(holder_flow.net_flow_notional, prefix='$')}"
            )
    return reasons


def compute_holder_flow(current: dict[str, Any], previous: dict[str, Any]) -> HolderFlow:
    current_holders = holder_map(current)
    previous_holders = holder_map(previous)
    if not current_holders or not previous_holders:
        return HolderFlow(
            available=False,
            reason=(
                "Holder-level flow requires both snapshots to include holders; "
                "older daily snapshots only have aggregate fields."
            ),
        )

    current_wallets = set(current_holders)
    previous_wallets = set(previous_holders)
    common_wallets = current_wallets & previous_wallets
    new_holders = sorted(
        [current_holders[wallet] for wallet in current_wallets - previous_wallets],
        key=lambda holder: float(holder.get("current_value", 0.0)),
        reverse=True,
    )
    exited_holders = sorted(
        [previous_holders[wallet] for wallet in previous_wallets - current_wallets],
        key=lambda holder: float(holder.get("current_value", 0.0)),
        reverse=True,
    )

    increased: list[dict[str, Any]] = []
    decreased: list[dict[str, Any]] = []
    continuing_value_delta = 0.0
    increased_notional = 0.0
    decreased_notional = 0.0

    for wallet in common_wallets:
        current_holder = current_holders[wallet]
        previous_holder = previous_holders[wallet]
        current_size = float(current_holder.get("size", 0.0))
        previous_size = float(previous_holder.get("size", 0.0))
        current_price = float(current_holder.get("current_price", current.get("current_price", 0.0)))
        size_delta = current_size - previous_size
        value_delta = float(current_holder.get("current_value", 0.0)) - float(
            previous_holder.get("current_value", 0.0)
        )
        continuing_value_delta += value_delta
        size_threshold = max(abs(previous_size) * HOLDER_SIZE_DELTA_RATIO, 1e-9)
        if size_delta > size_threshold:
            notional_delta = size_delta * current_price
            increased_notional += notional_delta
            increased.append(
                {
                    **current_holder,
                    "size_delta": size_delta,
                    "notional_delta": notional_delta,
                    "value_delta": value_delta,
                }
            )
        elif size_delta < -size_threshold:
            notional_delta = abs(size_delta) * current_price
            decreased_notional += notional_delta
            decreased.append(
                {
                    **current_holder,
                    "size_delta": size_delta,
                    "notional_delta": -notional_delta,
                    "value_delta": value_delta,
                }
            )

    increased.sort(key=lambda holder: float(holder.get("notional_delta", 0.0)), reverse=True)
    decreased.sort(key=lambda holder: abs(float(holder.get("notional_delta", 0.0))), reverse=True)

    return HolderFlow(
        available=True,
        new_holders=new_holders,
        exited_holders=exited_holders,
        increased_holders=increased,
        decreased_holders=decreased,
        added_value=sum(float(holder.get("current_value", 0.0)) for holder in new_holders),
        exited_value=sum(float(holder.get("current_value", 0.0)) for holder in exited_holders),
        increased_notional=increased_notional,
        decreased_notional=decreased_notional,
        continuing_value_delta=continuing_value_delta,
    )


def holder_map(position: dict[str, Any]) -> dict[str, dict[str, Any]]:
    holders = position.get("holders")
    if not isinstance(holders, list) or not holders:
        return {}
    mapped: dict[str, dict[str, Any]] = {}
    for holder in holders:
        if not isinstance(holder, dict):
            continue
        wallet = str(holder.get("proxy_wallet", "")).lower()
        if wallet:
            mapped[wallet] = holder
    return mapped


def trader_quality(position: dict[str, Any]) -> dict[str, Any]:
    holders = [holder for holder in position.get("holders", []) if isinstance(holder, dict)]
    holder_count = int(position.get("holder_count", len(holders)))
    total_value = float(position.get("total_current_value", 0.0))
    if not holders:
        return {
            "label": "holder_detail_unavailable",
            "top_50_holders": 0,
            "top_100_holders": 0,
            "top_250_holders": 0,
            "median_rank": None,
            "top_holder_value_share": None,
            "top_5_value_share": None,
            "verified_holders": 0,
            "positive_pnl_holders": 0,
            "median_percent_pnl": None,
            "flags": ["holder detail unavailable"],
        }

    ranks = [int(holder.get("rank", 999_999)) for holder in holders]
    holder_values = sorted(
        [float(holder.get("current_value", 0.0)) for holder in holders], reverse=True
    )
    top_holder_value_share = holder_values[0] / total_value if total_value > 0 else 0.0
    top_5_value_share = sum(holder_values[:5]) / total_value if total_value > 0 else 0.0
    percent_pnls = [float(holder.get("percent_pnl", 0.0)) for holder in holders]
    median_percent_pnl = median(percent_pnls)
    top_50_holders = sum(1 for rank in ranks if rank <= 50)
    top_100_holders = sum(1 for rank in ranks if rank <= 100)
    top_250_holders = sum(1 for rank in ranks if rank <= 250)
    verified_holders = sum(1 for holder in holders if bool(holder.get("verified_badge", False)))
    positive_pnl_holders = sum(1 for holder in holders if float(holder.get("cash_pnl", 0.0)) > 0)

    flags: list[str] = []
    if top_holder_value_share > 0.65:
        label = "whale_concentrated"
        flags.append("one holder controls most consensus value")
    elif top_100_holders >= 2 and top_250_holders >= 4 and top_holder_value_share <= 0.50:
        label = "broad_high_quality"
    elif top_250_holders >= 3 and top_holder_value_share <= 0.65:
        label = "solid_top_trader_cluster"
    elif holder_count >= settings.min_shared_holders and top_250_holders >= 1:
        label = "thin_but_notable"
    else:
        label = "thin_or_lower_rank"

    if median_percent_pnl <= -25:
        flags.append("median holder is deeply underwater")
    if top_5_value_share > 0.85 and holder_count > 5:
        flags.append("top five holders dominate value")
    if positive_pnl_holders == 0:
        flags.append("no sampled holders have positive cash PnL")

    return {
        "label": label,
        "top_50_holders": top_50_holders,
        "top_100_holders": top_100_holders,
        "top_250_holders": top_250_holders,
        "median_rank": median(ranks),
        "top_holder_value_share": top_holder_value_share,
        "top_5_value_share": top_5_value_share,
        "verified_holders": verified_holders,
        "positive_pnl_holders": positive_pnl_holders,
        "median_percent_pnl": median_percent_pnl,
        "flags": flags,
    }


def contradictory_groups_for(payload: dict[str, Any]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for position in payload.get("consensus_positions", []):
        condition_id = str(position.get("condition_id", ""))
        if not condition_id:
            continue
        grouped.setdefault(condition_id, []).append(position)

    contradictions: list[dict[str, Any]] = []
    for condition_id, positions in grouped.items():
        outcomes = {str(position.get("outcome", "")) for position in positions}
        if len(outcomes) < 2:
            continue
        positions.sort(key=position_sort_key, reverse=True)
        holder_sets = {position["id"]: set(holder_map(position)) for position in positions}
        overlap_count = 0
        for index, position in enumerate(positions):
            for other in positions[index + 1 :]:
                overlap_count += len(holder_sets[position["id"]] & holder_sets[other["id"]])
        contradictions.append(
            {
                "condition_id": condition_id,
                "title": positions[0].get("title", "Unknown market"),
                "positions": positions,
                "holder_overlap_count": overlap_count,
                "total_value": sum(float(position.get("total_current_value", 0.0)) for position in positions),
                "total_holders": sum(int(position.get("holder_count", 0)) for position in positions),
            }
        )
    contradictions.sort(
        key=lambda group: (group["total_holders"], group["total_value"]),
        reverse=True,
    )
    return contradictions


def build_action_queue(
    current_payload: dict[str, Any],
    changes: list[Change],
    quality_by_id: dict[str, dict[str, Any]],
    contradictory_ids: set[str],
) -> dict[str, list[dict[str, Any]]]:
    current_by_id = {
        position["id"]: position
        for position in current_payload.get("consensus_positions", [])
    }
    changed_by_id = {change.position["id"]: change for change in changes}
    fresh: list[dict[str, Any]] = []
    unwind: list[dict[str, Any]] = []
    manual_review: list[dict[str, Any]] = []

    for change in changes:
        position = current_by_id.get(change.position["id"], change.position)
        quality = quality_by_id.get(position["id"], {})
        if should_flag_unwind(change):
            unwind.append(action_row(position, change, quality, "Distribution or unwind"))
        if position["id"] in contradictory_ids:
            manual_review.append(action_row(position, change, quality, "Contradictory consensus"))
        elif quality.get("label") == "whale_concentrated":
            manual_review.append(action_row(position, change, quality, "Whale-concentrated"))
        elif "median holder is deeply underwater" in quality.get("flags", []):
            manual_review.append(action_row(position, change, quality, "Underwater consensus"))
        elif should_flag_fresh_accumulation(change, quality):
            fresh.append(action_row(position, change, quality, "Fresh accumulation watch"))

    for position in current_payload.get("consensus_positions", []):
        if position["id"] in changed_by_id:
            continue
        quality = quality_by_id.get(position["id"], {})
        if position["id"] in contradictory_ids:
            manual_review.append(action_row(position, None, quality, "Contradictory consensus"))
        elif quality.get("label") == "whale_concentrated":
            manual_review.append(action_row(position, None, quality, "Whale-concentrated"))
        elif "median holder is deeply underwater" in quality.get("flags", []):
            manual_review.append(action_row(position, None, quality, "Underwater consensus"))

    stable = [
        action_row(position, None, quality_by_id.get(position["id"], {}), "Stable crowded watch")
        for position in current_payload.get("consensus_positions", [])
        if position["id"] not in changed_by_id
        and position["id"] not in contradictory_ids
        and quality_by_id.get(position["id"], {}).get("label") != "whale_concentrated"
    ][:15]

    return {
        "fresh": sorted_unique_rows(fresh),
        "unwind": sorted_unique_rows(unwind),
        "manual_review": sorted_unique_rows(manual_review),
        "stable": stable,
    }


def should_flag_fresh_accumulation(change: Change, quality: dict[str, Any]) -> bool:
    if change.kind not in {"new", "changed", "baseline"}:
        return False
    if quality.get("label") == "whale_concentrated":
        return False
    if change.kind in {"new", "baseline"}:
        return True
    previous_value = max(
        float(change.previous.get("total_current_value", 0.0)) if change.previous else 0.0,
        1.0,
    )
    value_ratio = change.value_delta / previous_value
    return (
        change.holder_delta >= ACTION_HOLDER_DELTA
        or change.value_delta >= ACTION_VALUE_DELTA
        or value_ratio >= ACTION_VALUE_RATIO
        or (
            change.holder_flow.available
            and change.holder_flow.net_flow_notional >= ACTION_FLOW_NOTIONAL
        )
    )


def should_flag_unwind(change: Change) -> bool:
    if change.kind == "removed":
        return True
    previous_value = max(
        float(change.previous.get("total_current_value", 0.0)) if change.previous else 0.0,
        1.0,
    )
    value_ratio = change.value_delta / previous_value
    return (
        change.holder_delta <= -ACTION_HOLDER_DELTA
        or change.value_delta <= -ACTION_VALUE_DELTA
        or value_ratio <= -ACTION_VALUE_RATIO
        or (
            change.holder_flow.available
            and change.holder_flow.net_flow_notional <= -ACTION_FLOW_NOTIONAL
        )
    )


def action_row(
    position: dict[str, Any],
    change: Optional[Change],
    quality: dict[str, Any],
    label: str,
) -> dict[str, Any]:
    if change is None:
        changed_text = "No significant aggregate change"
    elif change.kind in {"new", "baseline"}:
        changed_text = "; ".join(change.reasons)
    elif change.kind == "removed":
        changed_text = "Removed from current consensus"
    else:
        changed_text = (
            f"holders {signed_int(change.holder_delta)}, "
            f"value {signed(change.value_delta, prefix='$')}, "
            f"price {signed(change.price_delta)}"
        )
        if change.holder_flow.available:
            changed_text += (
                f", net holder-flow {signed(change.holder_flow.net_flow_notional, prefix='$')}"
            )

    return {
        "position": position,
        "change": change,
        "quality": quality,
        "label": label,
        "changed_text": changed_text,
    }


def sorted_unique_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda item: position_sort_key(item["position"]), reverse=True):
        position_id = row["position"]["id"]
        if position_id in seen:
            continue
        seen.add(position_id)
        unique.append(row)
    return unique


def render_report(
    current_payload: dict[str, Any],
    prior: Optional[PriorSnapshot],
    changes: list[Change],
    quality_by_id: dict[str, dict[str, Any]],
    contradiction_groups: list[dict[str, Any]],
    contradictory_ids: set[str],
    action_queue: dict[str, list[dict[str, Any]]],
    current_path: Path,
    report_path: Path,
) -> str:
    stats = current_payload["stats"]
    lines = [
        "# Enhanced Polymarket consensus analysis",
        "",
        f"Generated at: {current_payload['generated_at']}",
        f"Current enhanced snapshot: {current_path}",
        f"Saved report: {report_path}",
        f"Compared with: {prior.path if prior else 'none'}"
        + (f" ({prior.source})" if prior else ""),
        (
            "Scan: "
            f"{stats['tracked_traders']} traders, "
            f"{stats['traders_with_positions']} with positions, "
            f"{stats['total_positions']} positions, "
            f"{stats['unique_consensus_positions']} consolidated positions"
        ),
        (
            "Filters: "
            f"top {settings.leaderboard_limit} traders, "
            f"min ${settings.min_position_current_value:,.0f} current value per trader position, "
            f"min {settings.min_shared_holders} similar holders"
        ),
        (
            "Holder-flow note: holder increases/decreases compare snapshot-to-snapshot "
            "position size; value changes can still include market price movement."
        ),
    ]
    warnings = current_payload.get("warnings") or []
    if warnings:
        lines.append(f"Warnings: {'; '.join(warnings)}")
    lines.append("")
    if prior is None:
        lines.append("No prior snapshot was available, so this run is the enhanced baseline.")
    elif not changes:
        lines.append("No significant aggregate consensus changes found.")
    else:
        lines.append(f"Significant aggregate changes: {len(changes)}")

    lines.extend(render_action_queue(action_queue))
    lines.extend(render_contradictions(contradiction_groups, quality_by_id))
    lines.extend(render_changes_with_flow(changes, quality_by_id, contradictory_ids))
    lines.extend(render_unchanged(current_payload, changes))
    return "\n".join(lines)


def render_action_queue(action_queue: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines = ["", "## Action review queue"]
    lines.extend(
        render_action_table(
            "Fresh accumulation / watch candidates",
            action_queue["fresh"],
        )
    )
    lines.extend(
        render_action_table(
            "Distribution / crowding unwind",
            action_queue["unwind"],
        )
    )
    lines.extend(
        render_action_table(
            "Avoid or manual-review flags",
            action_queue["manual_review"],
        )
    )
    lines.extend(
        render_action_table(
            "Stable crowded watchlist",
            action_queue["stable"],
        )
    )
    return lines


def render_action_table(title: str, rows: list[dict[str, Any]]) -> list[str]:
    lines = ["", f"### {title}", ""]
    if not rows:
        lines.append("None.")
        return lines
    lines.extend(
        [
            "| Market | Holders | Value | Price | Quality | Change / reason |",
            "|---|---:|---:|---:|---|---|",
        ]
    )
    for row in rows:
        position = row["position"]
        quality = row["quality"]
        lines.append(
            "| "
            f"{market_link(position)} | "
            f"{int(position.get('holder_count', 0))} | "
            f"{money(position.get('total_current_value', 0.0))} | "
            f"{price(position.get('current_price', 0.0))} | "
            f"{quality_label(quality)} | "
            f"{clean_cell(row['changed_text'])} |"
        )
    return lines


def render_contradictions(
    contradiction_groups: list[dict[str, Any]],
    quality_by_id: dict[str, dict[str, Any]],
) -> list[str]:
    lines = ["", "## Contradictory exposure markets", ""]
    if not contradiction_groups:
        lines.append("No markets had consensus positions on multiple outcomes.")
        return lines

    for group in contradiction_groups:
        lines.append(
            f"### {clean_text(str(group['title']))} "
            f"({len(group['positions'])} outcomes, {group['total_holders']} holder-slots, "
            f"{money(group['total_value'])})"
        )
        if group["holder_overlap_count"]:
            lines.append(
                f"Holder overlap across outcomes: {group['holder_overlap_count']} wallet overlap(s)."
            )
        lines.extend(
            [
                "",
                "| Outcome | Holders | Value | Price | Quality |",
                "|---|---:|---:|---:|---|",
            ]
        )
        for position in group["positions"]:
            lines.append(
                "| "
                f"{clean_cell(str(position.get('outcome', 'Unknown')))} | "
                f"{int(position.get('holder_count', 0))} | "
                f"{money(position.get('total_current_value', 0.0))} | "
                f"{price(position.get('current_price', 0.0))} | "
                f"{quality_label(quality_by_id.get(position['id'], {}))} |"
            )
        lines.append("")
    return lines


def render_changes_with_flow(
    changes: list[Change],
    quality_by_id: dict[str, dict[str, Any]],
    contradictory_ids: set[str],
) -> list[str]:
    lines = ["", "## Changed positions with holder flow"]
    if not changes:
        lines.extend(["", "No significant position changes."])
        return lines

    for change in changes:
        position = change.position
        previous = change.previous
        quality = quality_by_id.get(position["id"], {})
        tags = [change.kind.upper(), quality_label(quality)]
        if position["id"] in contradictory_ids:
            tags.append("contradictory")
        lines.append("")
        lines.append(f"### {market_link(position)}")
        lines.append(f"Tags: {', '.join(tags)}")
        if previous is None or change.kind in {"new", "baseline"}:
            lines.append(
                "New: "
                f"holders={position['holder_count']}, "
                f"value={money(position['total_current_value'])}, "
                f"price={price(position['current_price'])}"
            )
        elif change.kind == "removed":
            lines.append(
                "Previous: "
                f"holders={previous['holder_count']}, "
                f"value={money(previous['total_current_value'])}, "
                f"price={price(previous['current_price'])}"
            )
            lines.append("New: removed from the consolidated list")
        else:
            lines.extend(
                [
                    f"Holders: {previous['holder_count']} -> {position['holder_count']} ({signed_int(change.holder_delta)})",
                    (
                        "Value: "
                        f"{money(previous['total_current_value'])} -> "
                        f"{money(position['total_current_value'])} "
                        f"({signed(change.value_delta, prefix='$')})"
                    ),
                    (
                        "Price: "
                        f"{price(previous['current_price'])} -> "
                        f"{price(position['current_price'])} "
                        f"({signed(change.price_delta)})"
                    ),
                ]
            )
        lines.append(f"Why: {'; '.join(change.reasons)}")
        lines.extend(render_holder_flow(change.holder_flow))
        flags = quality.get("flags") or []
        if flags:
            lines.append(f"Quality flags: {'; '.join(flags)}")
    return lines


def render_holder_flow(holder_flow: HolderFlow) -> list[str]:
    if not holder_flow.available:
        return [f"Holder flow: unavailable. {holder_flow.reason}"]

    lines = [
        (
            "Holder flow: "
            f"new={len(holder_flow.new_holders)} ({money(holder_flow.added_value)}), "
            f"exited={len(holder_flow.exited_holders)} ({money(holder_flow.exited_value)}), "
            f"increased_size={len(holder_flow.increased_holders)} "
            f"({money(holder_flow.increased_notional)} current notional), "
            f"decreased_size={len(holder_flow.decreased_holders)} "
            f"({money(holder_flow.decreased_notional)} current notional), "
            f"net={signed(holder_flow.net_flow_notional, prefix='$')}"
        )
    ]
    if holder_flow.new_holders:
        lines.append(f"New holders: {holder_names(holder_flow.new_holders, 'current_value')}")
    if holder_flow.exited_holders:
        lines.append(f"Exited holders: {holder_names(holder_flow.exited_holders, 'current_value')}")
    if holder_flow.increased_holders:
        lines.append(f"Increased size: {holder_names(holder_flow.increased_holders, 'notional_delta')}")
    if holder_flow.decreased_holders:
        lines.append(f"Decreased size: {holder_names(holder_flow.decreased_holders, 'notional_delta')}")
    return lines


def holder_names(holders: list[dict[str, Any]], value_key: str) -> str:
    rendered: list[str] = []
    for holder in holders[:MAX_HOLDER_NAMES]:
        value = float(holder.get(value_key, 0.0))
        rendered.append(
            f"{clean_text(str(holder.get('user_name', holder.get('proxy_wallet', 'unknown'))))} "
            f"({money(abs(value))})"
        )
    remaining = len(holders) - len(rendered)
    if remaining > 0:
        rendered.append(f"+{remaining} more")
    return ", ".join(rendered)


def render_unchanged(current_payload: dict[str, Any], changes: list[Change]) -> list[str]:
    changed_ids = {change.position["id"] for change in changes}
    unchanged = [
        position
        for position in current_payload.get("consensus_positions", [])
        if position["id"] not in changed_ids
    ]
    lines = ["", "## Unchanged positions", ""]
    if not unchanged:
        lines.append("None.")
        return lines

    lines.extend(
        [
            "| Market | Holders | Value | Price |",
            "|---|---:|---:|---:|",
        ]
    )
    for position in unchanged:
        lines.append(
            "| "
            f"{market_link(position)} | "
            f"{int(position.get('holder_count', 0))} | "
            f"{money(position.get('total_current_value', 0.0))} | "
            f"{price(position.get('current_price', 0.0))} |"
        )
    return lines


def change_sort_key(change: Change) -> tuple[int, float, float]:
    position = change.position
    return (
        int(position.get("holder_count", 0)),
        float(position.get("total_current_value", 0.0)),
        abs(change.value_delta),
    )


def position_sort_key(position: dict[str, Any]) -> tuple[int, float]:
    return (
        int(position.get("holder_count", 0)),
        float(position.get("total_current_value", 0.0)),
    )


def market_link(position: dict[str, Any]) -> str:
    market = (
        f"{clean_text(str(position.get('title', 'Unknown market')))} - "
        f"{clean_text(str(position.get('outcome', 'Unknown outcome')))}"
    )
    slug = position.get("slug")
    if slug:
        return f"[{clean_cell(market)}](https://polymarket.com/market/{slug})"
    return clean_cell(market)


def quality_label(quality: dict[str, Any]) -> str:
    label = str(quality.get("label", "unknown"))
    top_250 = quality.get("top_250_holders", 0)
    top_share = quality.get("top_holder_value_share")
    parts = [label]
    if top_250:
        parts.append(f"top250={top_250}")
    if top_share is not None:
        parts.append(f"top holder {float(top_share):.0%}")
    return clean_cell(", ".join(parts))


def money(value: Any) -> str:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = 0.0
    return f"${parsed:,.0f}"


def price(value: Any) -> str:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = 0.0
    return f"{parsed:.3f}"


def signed(value: float, prefix: str = "") -> str:
    if abs(value) < 0.0005:
        value = 0.0
    sign = "+" if value >= 0 else "-"
    magnitude = abs(value)
    if prefix == "$":
        return f"{sign}{prefix}{magnitude:,.0f}"
    if magnitude >= 10:
        return f"{sign}{magnitude:.0f}"
    return f"{sign}{magnitude:.3f}"


def signed_int(value: int) -> str:
    return f"{value:+d}"


def clean_text(value: str) -> str:
    return " ".join(value.split())


def clean_cell(value: str) -> str:
    return clean_text(value).replace("|", "/")


if __name__ == "__main__":
    main()
