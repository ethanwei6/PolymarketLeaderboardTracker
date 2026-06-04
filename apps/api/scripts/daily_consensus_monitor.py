from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.services.scanner import TraderIntelligenceService
from app.storage.repository import SnapshotRepository


DEFAULT_HISTORY_DIR = Path("data/daily_consensus_snapshots")
DEFAULT_DATABASE_PATH = Path("data/daily_consensus_monitor.db")


@dataclass
class Change:
    kind: str
    position: dict[str, Any]
    previous: Optional[dict[str, Any]]
    reasons: list[str]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the Polymarket consensus scraper and report daily changes."
    )
    parser.add_argument("--history-dir", type=Path, default=DEFAULT_HISTORY_DIR)
    parser.add_argument("--database-path", type=Path, default=DEFAULT_DATABASE_PATH)
    parser.add_argument("--date", default=datetime.now().date().isoformat())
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
    current_path = args.history_dir / f"{args.date}.json"
    prior_path = latest_prior_snapshot(args.history_dir, current_path)
    prior_payload = load_json(prior_path) if prior_path is not None else None

    current_path.write_text(json.dumps(current_payload, indent=2), encoding="utf-8")
    changes = compare_snapshots(current_payload, prior_payload)
    print(render_report(current_payload, prior_payload, changes, current_path, prior_path))


def latest_prior_snapshot(history_dir: Path, current_path: Path) -> Optional[Path]:
    candidates = sorted(
        path
        for path in history_dir.glob("*.json")
        if path.name != current_path.name and path.name < current_path.name
    )
    return candidates[-1] if candidates else None


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def compare_snapshots(
    current_payload: dict[str, Any], prior_payload: Optional[dict[str, Any]]
) -> list[Change]:
    if prior_payload is None:
        return [
            Change(
                kind="baseline",
                position=position,
                previous=None,
                reasons=["No prior daily snapshot exists; saved today's baseline."],
            )
            for position in top_positions(current_payload, limit=10)
        ]

    prior_by_id = {
        position["id"]: position
        for position in prior_payload.get("consensus_positions", [])
    }
    current_by_id = {
        position["id"]: position
        for position in current_payload.get("consensus_positions", [])
    }
    changes: list[Change] = []

    for position_id, position in current_by_id.items():
        previous = prior_by_id.get(position_id)
        if previous is None:
            if is_meaningful_new_position(position):
                changes.append(
                    Change(
                        kind="new",
                        position=position,
                        previous=None,
                        reasons=[
                            f"New consensus position with {position['holder_count']} holders",
                            f"total_current_value ${position['total_current_value']:,.0f}",
                        ],
                    )
                )
            continue

        reasons = changed_reasons(position, previous)
        if reasons:
            changes.append(
                Change(
                    kind="changed",
                    position=position,
                    previous=previous,
                    reasons=reasons,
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
                reasons=["Dropped out of the current consensus list."],
            )
        )

    return sorted(changes, key=change_priority, reverse=True)


def change_map(changes: list[Change]) -> dict[str, Change]:
    return {change.position["id"]: change for change in changes}


def top_positions(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    return list(payload.get("consensus_positions", []))[:limit]


def is_meaningful_new_position(position: dict[str, Any]) -> bool:
    return (
        position.get("holder_count", 0) >= 5
        or position.get("smart_money_score", 0.0) >= 40
        or position.get("total_current_value", 0.0) >= 5000
    )


def changed_reasons(current: dict[str, Any], previous: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    holder_delta = int(current["holder_count"]) - int(previous["holder_count"])
    holder_ratio = abs(holder_delta) / max(int(previous["holder_count"]), 1)
    value_delta = float(current["total_current_value"]) - float(previous["total_current_value"])
    value_ratio = abs(value_delta) / max(float(previous["total_current_value"]), 1.0)
    price_delta = float(current["current_price"]) - float(previous["current_price"])
    potential_delta = float(current["potential_return"]) - float(previous["potential_return"])

    if abs(holder_delta) >= 3 or holder_ratio >= 0.30:
        reasons.append(f"holder_count {signed(holder_delta)} to {current['holder_count']}")
    if abs(value_delta) >= 500 or value_ratio >= 0.50:
        reasons.append(f"total_current_value {signed(value_delta, prefix='$')}")
    if abs(price_delta) >= 0.05:
        reasons.append(f"current_price {signed(price_delta)} to {current['current_price']:.3f}")
    if abs(potential_delta) >= 0.50:
        reasons.append(f"potential_return {signed(potential_delta)} to {current['potential_return']:.2f}")
    return reasons


def change_priority(change: Change) -> float:
    position = change.position
    return (
        float(position.get("smart_money_score", 0.0))
        + 100 * float(position.get("top_trader_weight_share", 0.0))
        + min(float(position.get("total_current_value", 0.0)) / 10000, 25)
        + 2 * len(change.reasons)
    )


def render_report(
    current_payload: dict[str, Any],
    prior_payload: Optional[dict[str, Any]],
    changes: list[Change],
    current_path: Path,
    prior_path: Optional[Path],
) -> str:
    stats = current_payload["stats"]
    lines = [
        "# Polymarket consensus change report",
        "",
        f"Generated at: {current_payload['generated_at']}",
        f"Current snapshot: {current_path}",
        f"Prior snapshot: {prior_path if prior_path else 'none'}",
        (
            "Scan: "
            f"{stats['tracked_traders']} traders, "
            f"{stats['traders_with_positions']} with positions, "
            f"{stats['total_positions']} positions, "
            f"{stats['unique_consensus_positions']} positions above the holder threshold"
        ),
    ]
    warnings = current_payload.get("warnings") or []
    if warnings:
        lines.append(f"Warnings: {'; '.join(warnings)}")
    lines.append("")

    if prior_payload is None:
        lines.append("No prior snapshot existed, so today's run established the baseline.")
    elif not changes:
        lines.append("No significant consensus changes found.")
    else:
        lines.append(f"Significant changes: {len(changes)}")

    lines.extend(render_changes_section(changes))
    lines.extend(render_unchanged_section(current_payload, changes, prior_payload))

    return "\n".join(lines)


def render_changes_section(changes: list[Change]) -> list[str]:
    lines = ["", "**Changed positions**"]
    if not changes:
        lines.append("")
        lines.append("No significant position changes.")
        return lines

    for change in changes:
        position = change.position
        previous = change.previous
        lines.append("")
        lines.append(f"- **[{change.kind.upper()}] {position['title']} - {position['outcome']}**")
        if previous is None or change.kind == "new":
            lines.append(
                "  New: "
                f"holders={position['holder_count']}, "
                f"value=${position['total_current_value']:,.0f}, "
                f"price={position['current_price']:.3f}"
            )
        elif change.kind == "removed":
            lines.append(
                "  Previous: "
                f"holders={previous['holder_count']}, "
                f"value=${previous['total_current_value']:,.0f}, "
                f"price={previous['current_price']:.3f}"
            )
            lines.append("  New: removed from the consolidated list")
        else:
            lines.extend(
                [
                    f"  Holders: {previous['holder_count']} -> {position['holder_count']}",
                    (
                        "  Value: "
                        f"${previous['total_current_value']:,.0f} -> "
                        f"${position['total_current_value']:,.0f}"
                    ),
                    f"  Price: {previous['current_price']:.3f} -> {position['current_price']:.3f}",
                ]
            )
        lines.append(f"  Why: {'; '.join(change.reasons)}")
        lines.append(f"  Traders: {', '.join(position.get('sample_traders', []))}")
        slug = position.get("slug")
        if slug:
            lines.append(f"  URL: https://polymarket.com/market/{slug}")
    return lines


def render_unchanged_section(
    current_payload: dict[str, Any],
    changes: list[Change],
    prior_payload: Optional[dict[str, Any]],
) -> list[str]:
    changed_ids = set(change_map(changes))
    unchanged = [
        position
        for position in current_payload.get("consensus_positions", [])
        if position["id"] not in changed_ids
    ]
    title = "Baseline positions" if prior_payload is None else "Unchanged positions"
    lines = ["", f"## {title}", ""]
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
        market = f"{position['title']} - {position['outcome']}"
        slug = position.get("slug")
        if slug:
            market = f"[{market}](https://polymarket.com/market/{slug})"
        lines.append(
            "| "
            f"{market} | "
            f"{position['holder_count']} | "
            f"${position['total_current_value']:,.0f} | "
            f"{position['current_price']:.3f} |"
        )
    return lines


def signed(value: float, prefix: str = "") -> str:
    sign = "+" if value >= 0 else "-"
    magnitude = abs(value)
    if prefix == "$":
        return f"{sign}{prefix}{magnitude:,.0f}"
    if magnitude >= 10:
        return f"{sign}{magnitude:.0f}"
    return f"{sign}{magnitude:.3f}"


if __name__ == "__main__":
    main()
