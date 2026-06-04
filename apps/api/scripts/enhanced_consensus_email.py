from __future__ import annotations

import argparse
import html
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:
    from enhanced_consensus_analysis import (
        DEFAULT_DAILY_HISTORY_DIR,
        DEFAULT_HISTORY_DIR,
        PriorSnapshot,
        build_action_queue,
        compare_snapshots,
        contradictory_groups_for,
        ensure_utc,
        latest_prior_snapshot,
        load_json_or_none,
        payload_generated_at,
        position_sort_key,
        price,
        signed,
        signed_int,
        trader_quality,
    )
except ModuleNotFoundError:
    from scripts.enhanced_consensus_analysis import (
        DEFAULT_DAILY_HISTORY_DIR,
        DEFAULT_HISTORY_DIR,
        PriorSnapshot,
        build_action_queue,
        compare_snapshots,
        contradictory_groups_for,
        ensure_utc,
        latest_prior_snapshot,
        load_json_or_none,
        payload_generated_at,
        position_sort_key,
        price,
        signed,
        signed_int,
        trader_quality,
    )


DEFAULT_EMAIL_DIR = Path("data/enhanced_consensus_emails")
MAX_ACTION_ROWS = 8
MAX_MANUAL_ROWS = 6
MAX_CONTRADICTION_GROUPS = 4
MAX_STABLE_ROWS = 5


@dataclass(frozen=True)
class EmailArtifact:
    subject: str
    html_path: Path
    text_path: Path
    html_body: str
    text_body: str


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Render a concise email brief from enhanced Polymarket snapshots."
    )
    parser.add_argument("--history-dir", type=Path, default=DEFAULT_HISTORY_DIR)
    parser.add_argument("--daily-history-dir", type=Path, default=DEFAULT_DAILY_HISTORY_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_EMAIL_DIR)
    parser.add_argument("--current-snapshot", type=Path, default=None)
    parser.add_argument("--no-daily-fallback", action="store_true")
    args = parser.parse_args()

    artifact = build_email_artifact(
        history_dir=args.history_dir,
        daily_history_dir=None if args.no_daily_fallback else args.daily_history_dir,
        output_dir=args.output_dir,
        current_snapshot=args.current_snapshot,
    )
    print(f"subject={artifact.subject}")
    print(f"html_path={artifact.html_path}")
    print(f"text_path={artifact.text_path}")


def build_email_artifact(
    history_dir: Path = DEFAULT_HISTORY_DIR,
    daily_history_dir: Optional[Path] = DEFAULT_DAILY_HISTORY_DIR,
    output_dir: Path = DEFAULT_EMAIL_DIR,
    current_snapshot: Optional[Path] = None,
) -> EmailArtifact:
    current_path = current_snapshot or latest_snapshot_path(history_dir)
    current_payload = load_json_or_none(current_path)
    if current_payload is None:
        raise RuntimeError(f"Could not read enhanced snapshot: {current_path}")

    generated_at = payload_generated_at(current_payload) or ensure_utc(
        datetime.fromtimestamp(current_path.stat().st_mtime, tz=timezone.utc)
    )
    prior = latest_prior_snapshot(
        history_dir=history_dir,
        daily_history_dir=daily_history_dir,
        current_path=current_path,
        current_generated_at=generated_at,
    )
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

    subject = render_subject(
        current_payload=current_payload,
        changes=changes,
        action_queue=action_queue,
        contradiction_groups=contradiction_groups,
    )
    html_body = render_html_email(
        current_payload=current_payload,
        current_path=current_path,
        prior=prior,
        changes=changes,
        quality_by_id=quality_by_id,
        contradictory_ids=contradictory_ids,
        contradiction_groups=contradiction_groups,
        action_queue=action_queue,
    )
    text_body = render_text_email(
        current_payload=current_payload,
        current_path=current_path,
        prior=prior,
        changes=changes,
        quality_by_id=quality_by_id,
        contradictory_ids=contradictory_ids,
        action_queue=action_queue,
        contradiction_groups=contradiction_groups,
    )

    output_dir.mkdir(parents=True, exist_ok=True)
    snapshot_id = current_path.stem
    html_path = output_dir / f"{snapshot_id}.html"
    text_path = output_dir / f"{snapshot_id}.txt"
    html_path.write_text(html_body, encoding="utf-8")
    text_path.write_text(text_body, encoding="utf-8")
    (output_dir / "latest_email.html").write_text(html_body, encoding="utf-8")
    (output_dir / "latest_email.txt").write_text(text_body, encoding="utf-8")

    return EmailArtifact(
        subject=subject,
        html_path=html_path,
        text_path=text_path,
        html_body=html_body,
        text_body=text_body,
    )


def latest_snapshot_path(history_dir: Path) -> Path:
    snapshots = sorted(
        history_dir.glob("*.json"),
        key=lambda path: path.stat().st_mtime,
    )
    if not snapshots:
        raise RuntimeError(f"No enhanced snapshots found in {history_dir}")
    return snapshots[-1]


def render_subject(
    current_payload: dict[str, Any],
    changes: list[Any],
    action_queue: dict[str, list[dict[str, Any]]],
    contradiction_groups: list[dict[str, Any]],
) -> str:
    generated = payload_generated_at(current_payload)
    date_text = generated.date().isoformat() if generated else "latest"
    return (
        f"Polymarket daily trading brief - {date_text}: "
        f"{count_label(len(changes), 'change')}, "
        f"{count_label(len(action_queue['fresh']), 'accumulation')}, "
        f"{count_label(len(action_queue['unwind']), 'unwind')}, "
        f"{count_label(len(contradiction_groups), 'contradiction')}"
    )


def render_html_email(
    current_payload: dict[str, Any],
    current_path: Path,
    prior: Optional[PriorSnapshot],
    changes: list[Any],
    quality_by_id: dict[str, dict[str, Any]],
    contradictory_ids: set[str],
    contradiction_groups: list[dict[str, Any]],
    action_queue: dict[str, list[dict[str, Any]]],
) -> str:
    stats = current_payload["stats"]
    warnings = current_payload.get("warnings") or []
    generated_at = escape(str(current_payload.get("generated_at", "unknown")))
    prior_text = escape(f"{prior.path} ({prior.source})" if prior else "none")

    sections = [
        hero_section(
            title="Polymarket Daily Trading Brief",
            subtitle=(
                "Concise signal brief generated from top-trader consensus snapshots."
            ),
        ),
        summary_grid(
            [
                ("Changes", str(len(changes)), "holder/value/flow movement"),
                ("Accumulation", str(len(action_queue["fresh"])), "fresh watch candidates"),
                ("Unwinds", str(len(action_queue["unwind"])), "crowding fading"),
                ("Manual Review", str(len(action_queue["manual_review"])), "do not mirror blindly"),
                ("Contradictions", str(len(contradiction_groups)), "both sides crowded"),
                ("Consensus", str(stats["unique_consensus_positions"]), "positions clearing threshold"),
            ]
        ),
        meta_block(
            [
                f"Generated: {generated_at}",
                (
                    "Scan: "
                    f"{stats['tracked_traders']} traders, "
                    f"{stats['traders_with_positions']} with positions, "
                    f"{stats['total_positions']:,} positions"
                ),
                f"Compared with: {prior_text}",
                f"Snapshot: {escape(str(current_path))}",
            ],
            warnings,
        ),
        render_signal_table(
            title="Action Signals",
            subtitle="Material movement first. These are the rows most likely to deserve same-day attention.",
            rows=change_rows(changes, quality_by_id, contradictory_ids)[:MAX_ACTION_ROWS],
            empty="No material accumulation or unwind signals in this snapshot.",
            tone="action",
        ),
        render_queue_table(
            title="Fresh Accumulation / Watch",
            subtitle="New or strengthening consensus that is not whale-concentrated.",
            rows=action_queue["fresh"][:MAX_ACTION_ROWS],
            empty="No fresh accumulation candidates.",
            tone="good",
        ),
        render_queue_table(
            title="Distribution / Crowding Unwind",
            subtitle="Consensus that weakened, dropped below threshold, or had negative holder-flow.",
            rows=action_queue["unwind"][:MAX_ACTION_ROWS],
            empty="No distribution or unwind candidates.",
            tone="bad",
        ),
        render_queue_table(
            title="Manual Review / Avoid Blind Mirroring",
            subtitle=(
                "Crowded positions with contradictions, whale concentration, or underwater-holder flags. "
                "These can still be good trades, but the consensus signal is messy."
            ),
            rows=action_queue["manual_review"][:MAX_MANUAL_ROWS],
            empty="No manual-review flags.",
            tone="warn",
        ),
        render_contradiction_cards(
            contradiction_groups[:MAX_CONTRADICTION_GROUPS],
            quality_by_id,
        ),
        render_queue_table(
            title="Stable High-Conviction Watchlist",
            subtitle="Top stable, non-contradictory positions. Limited to keep the email scannable.",
            rows=action_queue["stable"][:MAX_STABLE_ROWS],
            empty="No stable watchlist rows.",
            tone="neutral",
        ),
        footer_block(),
    ]

    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{escape(render_subject(current_payload, changes, action_queue, contradiction_groups))}</title>"
        "</head>"
        "<body style=\"margin:0;background:#f5f7fb;color:#172033;"
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;\">"
        "<div style=\"max-width:920px;margin:0 auto;padding:24px 14px;\">"
        + "".join(sections)
        + "</div></body></html>"
    )


def render_text_email(
    current_payload: dict[str, Any],
    current_path: Path,
    prior: Optional[PriorSnapshot],
    changes: list[Any],
    quality_by_id: dict[str, dict[str, Any]],
    contradictory_ids: set[str],
    action_queue: dict[str, list[dict[str, Any]]],
    contradiction_groups: list[dict[str, Any]],
) -> str:
    stats = current_payload["stats"]
    signal_rows = change_rows(changes, quality_by_id, contradictory_ids)[:MAX_ACTION_ROWS]
    manual_rows = action_queue["manual_review"][:MAX_MANUAL_ROWS]
    stable_rows = action_queue["stable"][:MAX_STABLE_ROWS]
    lines = [
        "POLYMARKET DAILY TRADING BRIEF",
        "================================",
        "",
        "SUMMARY",
        f"- Changes: {len(changes)}",
        f"- Fresh accumulation: {len(action_queue['fresh'])}",
        f"- Distribution / unwind: {len(action_queue['unwind'])}",
        f"- Manual review: {len(action_queue['manual_review'])}",
        f"- Contradictory markets: {len(contradiction_groups)}",
        f"- Consensus positions: {stats['unique_consensus_positions']}",
        "",
        "SCAN",
        f"- Generated: {current_payload.get('generated_at', 'unknown')}",
        f"- Traders: {stats['tracked_traders']} scanned, {stats['traders_with_positions']} with positions",
        f"- Raw positions scraped: {stats['total_positions']:,}",
        f"- Compared with: {'previous enhanced snapshot' if prior else 'none'}",
        "",
        "ACTION SIGNALS",
        "Material movement first. Old/new values are stacked so Gmail wrapping does not hide the change.",
        "",
    ]
    if signal_rows:
        for index, row in enumerate(signal_rows, start=1):
            lines.extend(render_signal_text_block(index, row))
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "FRESH ACCUMULATION / WATCH",
            "New or strengthening consensus that is not whale-concentrated.",
            "",
        ]
    )
    if action_queue["fresh"]:
        for index, row in enumerate(action_queue["fresh"][:MAX_ACTION_ROWS], start=1):
            lines.extend(render_position_text_block(index, row))
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "DISTRIBUTION / CROWDING UNWIND",
            "Consensus that weakened, dropped below threshold, or had negative holder-flow.",
            "",
        ]
    )
    if action_queue["unwind"]:
        for index, row in enumerate(action_queue["unwind"][:MAX_ACTION_ROWS], start=1):
            lines.extend(render_position_text_block(index, row))
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "MANUAL REVIEW / AVOID BLIND MIRRORING",
            (
                "Crowded positions with contradictions, whale concentration, or underwater-holder flags. "
                f"Showing top {len(manual_rows)} of {len(action_queue['manual_review'])}."
            ),
            "",
        ]
    )
    if manual_rows:
        for index, row in enumerate(manual_rows, start=1):
            lines.extend(render_position_text_block(index, row))
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "CONTRADICTORY MARKETS",
            (
                "Both sides or multiple outcomes clear the holder threshold. "
                f"Showing top {min(len(contradiction_groups), MAX_CONTRADICTION_GROUPS)} "
                f"of {len(contradiction_groups)}."
            ),
            "",
        ]
    )
    if contradiction_groups:
        for index, group in enumerate(contradiction_groups[:MAX_CONTRADICTION_GROUPS], start=1):
            lines.extend(render_contradiction_text_block(index, group))
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "STABLE HIGH-CONVICTION WATCHLIST",
            f"Top {len(stable_rows)} stable, non-contradictory positions.",
            "",
        ]
    )
    if stable_rows:
        for index, row in enumerate(stable_rows, start=1):
            lines.extend(render_position_text_block(index, row, compact=True))
    else:
        lines.append("None.")

    lines.extend(
        [
            "",
            "NOTE",
            "Generated from local enhanced consensus snapshots under apps/api/data.",
        ]
    )

    return "\n".join(lines)


def render_signal_text_block(index: int, row: dict[str, Any]) -> list[str]:
    position = row["position"]
    change = row.get("change")
    lines = [
        f"{index}. {position_title(position)}",
        f"   Tags:    {', '.join(row.get('tags') or [row.get('label', 'changed')])}",
    ]
    if change is not None and getattr(change, "previous", None) is not None and change.kind == "changed":
        previous = change.previous
        lines.extend(
            [
                f"   Holders: {previous['holder_count']} -> {position['holder_count']} ({signed_int(change.holder_delta)})",
                (
                    "   Value:   "
                    f"{money(previous['total_current_value'])} -> "
                    f"{money(position['total_current_value'])} "
                    f"({signed(change.value_delta, prefix='$')})"
                ),
                (
                    "   Price:   "
                    f"{price(previous['current_price'])} -> "
                    f"{price(position['current_price'])} "
                    f"({signed(change.price_delta)})"
                ),
            ]
        )
        if change.holder_flow.available:
            lines.append(
                "   Flow:    "
                f"net {signed(change.holder_flow.net_flow_notional, prefix='$')}; "
                f"new {len(change.holder_flow.new_holders)}, "
                f"exited {len(change.holder_flow.exited_holders)}, "
                f"increased {len(change.holder_flow.increased_holders)}, "
                f"decreased {len(change.holder_flow.decreased_holders)}"
            )
    else:
        lines.extend(
            [
                f"   Holders: {int(position.get('holder_count', 0))}",
                f"   Value:   {money(position.get('total_current_value', 0.0))}",
                f"   Price:   {price(position.get('current_price', 0.0))}",
            ]
        )
    lines.extend(
        [
            f"   Quality: {quality_label_text(row.get('quality', {}))}",
            f"   Depth:   {quality_depth_text(row.get('quality', {}))}",
        ]
    )
    flags = quality_flags_text(row.get("quality", {}))
    if flags:
        lines.append(f"   Flags:   {flags}")
    lines.extend(
        [
            f"   Why:     {row.get('reason') or explain_row(row)}",
            f"   Link:    {market_url(position)}",
            "",
        ]
    )
    return lines


def render_position_text_block(
    index: int,
    row: dict[str, Any],
    compact: bool = False,
) -> list[str]:
    position = row["position"]
    quality = row.get("quality", {})
    lines = [
        f"{index}. {position_title(position)}",
        f"   Tag:     {row.get('label', 'watch')}",
        f"   Holders: {int(position.get('holder_count', 0))}",
        f"   Value:   {money(position.get('total_current_value', 0.0))}",
        f"   Price:   {price(position.get('current_price', 0.0))}",
        f"   Quality: {quality_label_text(quality)}",
        f"   Depth:   {quality_depth_text(quality)}",
    ]
    flags = quality_flags_text(quality)
    if flags:
        lines.append(f"   Flags:   {flags}")
    if not compact:
        lines.extend(
            [
                f"   Why:     {explain_row(row)}",
                f"   Link:    {market_url(position)}",
            ]
        )
    else:
        lines.append(f"   Link:    {market_url(position)}")
    lines.append("")
    return lines


def render_contradiction_text_block(index: int, group: dict[str, Any]) -> list[str]:
    lines = [
        f"{index}. {group['title']}",
        f"   Outcomes: {len(group['positions'])}",
        f"   Total holder-slots: {group['total_holders']}",
        f"   Total value: {money(group['total_value'])}",
    ]
    for position in group["positions"]:
        lines.append(
            "   - "
            f"{position.get('outcome', 'Unknown')}: "
            f"{int(position.get('holder_count', 0))} holders | "
            f"{money(position.get('total_current_value', 0.0))} | "
            f"price {price(position.get('current_price', 0.0))}"
        )
    lines.append("")
    return lines


def change_rows(
    changes: list[Any],
    quality_by_id: dict[str, dict[str, Any]],
    contradictory_ids: Optional[set[str]] = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    contradictory_ids = contradictory_ids or set()
    for change in changes:
        position = change.position
        quality = quality_by_id.get(position["id"], {})
        tags = change_tags(change.kind, quality, position["id"] in contradictory_ids)
        if change.kind in {"new", "baseline"}:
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
        rows.append(
            {
                "position": position,
                "change": change,
                "quality": quality,
                "changed_text": changed_text,
                "reason": "; ".join(change.reasons),
                "label": change.kind,
                "tags": tags,
            }
        )
    return sorted(rows, key=lambda item: position_sort_key(item["position"]), reverse=True)


def change_tags(kind: str, quality: dict[str, Any], is_contradictory: bool) -> list[str]:
    tags = [kind]
    label = quality.get("label")
    if label and label != "unknown":
        tags.append(str(label))
    if is_contradictory:
        tags.append("contradictory")

    deduped: list[str] = []
    for tag in tags:
        if tag not in deduped:
            deduped.append(tag)
    return deduped


def hero_section(title: str, subtitle: str) -> str:
    return card(
        f"<h1 style=\"margin:0 0 8px;font-size:24px;line-height:1.2;color:#101828;\">{escape(title)}</h1>"
        f"<p style=\"margin:0;color:#526070;font-size:14px;line-height:1.5;\">{escape(subtitle)}</p>",
        padding=22,
    )


def summary_grid(items: list[tuple[str, str, str]]) -> str:
    cells = []
    for label, value, detail in items:
        cells.append(
            "<td style=\"width:33.33%;padding:8px;vertical-align:top;\">"
            "<div style=\"border:1px solid #dbe3ef;border-radius:8px;padding:12px;background:#ffffff;\">"
            f"<div style=\"font-size:22px;font-weight:700;color:#101828;\">{escape(value)}</div>"
            f"<div style=\"font-size:12px;font-weight:700;color:#344054;margin-top:4px;\">{escape(label)}</div>"
            f"<div style=\"font-size:12px;color:#667085;margin-top:3px;\">{escape(detail)}</div>"
            "</div></td>"
        )
    rows = [
        "<tr>" + "".join(cells[index : index + 3]) + "</tr>"
        for index in range(0, len(cells), 3)
    ]
    return card(
        "<table role=\"presentation\" width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" "
        "style=\"border-collapse:collapse;\">"
        + "".join(rows)
        + "</table>",
        padding=8,
    )


def meta_block(lines: list[str], warnings: list[str]) -> str:
    body = "".join(
        f"<div style=\"font-size:13px;color:#475467;line-height:1.45;\">{line}</div>"
        for line in lines
    )
    if warnings:
        body += (
            "<div style=\"margin-top:10px;padding:10px;border-radius:8px;background:#fff7ed;"
            "color:#9a3412;font-size:13px;\">"
            + escape("; ".join(warnings))
            + "</div>"
        )
    return card(body)


def render_signal_table(
    title: str,
    subtitle: str,
    rows: list[dict[str, Any]],
    empty: str,
    tone: str,
) -> str:
    return render_table_card(title, subtitle, rows, empty, tone, include_reason=True)


def render_queue_table(
    title: str,
    subtitle: str,
    rows: list[dict[str, Any]],
    empty: str,
    tone: str,
) -> str:
    return render_table_card(title, subtitle, rows, empty, tone, include_reason=True)


def render_table_card(
    title: str,
    subtitle: str,
    rows: list[dict[str, Any]],
    empty: str,
    tone: str,
    include_reason: bool,
) -> str:
    header = section_header(title, subtitle)
    if not rows:
        return card(header + empty_state(empty))

    table_rows = []
    for row in rows:
        position = row["position"]
        quality = row.get("quality", {})
        table_rows.append(
            "<tr>"
            f"<td style=\"{td_style()}\">{market_cell(position)}"
            f"<div style=\"margin-top:6px;\">{badge(row.get('label', ''), tone)}</div></td>"
            f"<td style=\"{td_style(align='right')}\">{int(position.get('holder_count', 0))}</td>"
            f"<td style=\"{td_style(align='right')}\">{money(position.get('total_current_value', 0.0))}</td>"
            f"<td style=\"{td_style(align='right')}\">{price(position.get('current_price', 0.0))}</td>"
            f"<td style=\"{td_style()}\">{quality_summary(quality)}</td>"
            f"<td style=\"{td_style()}\">{escape(row.get('changed_text', ''))}"
            + (
                f"<div style=\"color:#667085;margin-top:5px;\">{escape(row.get('reason', explain_row(row)))}</div>"
                if include_reason
                else ""
            )
            + "</td></tr>"
        )
    return card(
        header
        + "<table width=\"100%\" cellspacing=\"0\" cellpadding=\"0\" style=\"border-collapse:collapse;font-size:13px;\">"
        + table_header(["Market", "Holders", "Value", "Price", "Quality", "Why it matters"])
        + "".join(table_rows)
        + "</table>"
    )


def render_contradiction_cards(
    contradiction_groups: list[dict[str, Any]],
    quality_by_id: dict[str, dict[str, Any]],
) -> str:
    header = section_header(
        "Contradictory Markets",
        "Markets where more than one outcome clears the holder threshold. Treat these as manual-review signals.",
    )
    if not contradiction_groups:
        return card(header + empty_state("No contradictory consensus markets."))

    body = header
    for group in contradiction_groups:
        outcomes = []
        for position in group["positions"]:
            quality = quality_by_id.get(position["id"], {})
            outcomes.append(
                "<div style=\"padding:8px 0;border-top:1px solid #eef2f7;\">"
                f"<strong>{escape(str(position.get('outcome', 'Unknown')))}</strong> "
                f"{int(position.get('holder_count', 0))} holders, "
                f"{money(position.get('total_current_value', 0.0))}, "
                f"price {price(position.get('current_price', 0.0))}"
                f"<div style=\"color:#667085;margin-top:3px;\">{quality_summary(quality)}</div>"
                "</div>"
            )
        body += (
            "<div style=\"border:1px solid #dbe3ef;border-radius:8px;padding:12px;margin-top:10px;\">"
            f"<div style=\"font-weight:700;color:#101828;line-height:1.35;\">{escape(str(group['title']))}</div>"
            f"<div style=\"font-size:12px;color:#667085;margin-top:3px;\">"
            f"{len(group['positions'])} outcomes, {group['total_holders']} holder-slots, "
            f"{money(group['total_value'])}</div>"
            + "".join(outcomes)
            + "</div>"
        )
    return card(body)


def footer_block() -> str:
    return (
        "<div style=\"font-size:12px;color:#667085;line-height:1.5;text-align:center;padding:12px;\">"
        "Generated from local enhanced consensus snapshots under apps/api/data."
        "</div>"
    )


def explain_row(row: dict[str, Any]) -> str:
    label = row.get("label", "")
    quality = row.get("quality", {})
    if label == "Contradictory consensus":
        return "Both sides clear consensus, so this is not a clean mirror signal."
    if label == "Whale-concentrated":
        return "One holder controls most of the value; breadth is weaker than holder count suggests."
    if label == "Underwater consensus":
        return "Median holder is deeply underwater; could be stale or trapped exposure."
    flags = quality.get("flags") or []
    if flags:
        return "; ".join(flags)
    return "Consensus remains notable; review market context before trading."


def section_header(title: str, subtitle: str) -> str:
    return (
        f"<h2 style=\"margin:0;font-size:18px;line-height:1.3;color:#101828;\">{escape(title)}</h2>"
        f"<p style=\"margin:6px 0 14px;color:#667085;font-size:13px;line-height:1.45;\">{escape(subtitle)}</p>"
    )


def table_header(labels: list[str]) -> str:
    cells = "".join(
        f"<th style=\"padding:9px 8px;border-bottom:1px solid #dbe3ef;text-align:{'right' if label in {'Holders', 'Value', 'Price'} else 'left'};"
        "font-size:11px;text-transform:uppercase;letter-spacing:.03em;color:#667085;background:#f8fafc;\">"
        f"{escape(label)}</th>"
        for label in labels
    )
    return f"<tr>{cells}</tr>"


def td_style(align: str = "left") -> str:
    return (
        f"padding:10px 8px;border-bottom:1px solid #eef2f7;vertical-align:top;"
        f"text-align:{align};color:#344054;line-height:1.35;"
    )


def market_cell(position: dict[str, Any]) -> str:
    title = position_title(position)
    slug = position.get("slug")
    if slug:
        return (
            f"<a href=\"https://polymarket.com/market/{escape_attr(str(slug))}\" "
            "style=\"color:#175cd3;text-decoration:none;font-weight:700;\">"
            f"{escape(title)}</a>"
        )
    return f"<strong>{escape(title)}</strong>"


def position_title(position: dict[str, Any]) -> str:
    return f"{position.get('title', 'Unknown market')} - {position.get('outcome', 'Unknown')}"


def quality_summary(quality: dict[str, Any]) -> str:
    label = str(quality.get("label", "unknown"))
    pieces = [label]
    top_250 = quality.get("top_250_holders")
    top_share = quality.get("top_holder_value_share")
    median_pnl = quality.get("median_percent_pnl")
    if top_250:
        pieces.append(f"top250={top_250}")
    if top_share is not None:
        pieces.append(f"top holder {float(top_share):.0%}")
    if median_pnl is not None:
        pieces.append(f"median PnL {float(median_pnl):+.0f}%")
    flags = quality.get("flags") or []
    if flags:
        pieces.append("; ".join(flags[:2]))
    return escape(", ".join(pieces))


def plain_quality_summary(quality: dict[str, Any]) -> str:
    label = str(quality.get("label", "unknown"))
    pieces = [label]
    top_250 = quality.get("top_250_holders")
    top_share = quality.get("top_holder_value_share")
    median_pnl = quality.get("median_percent_pnl")
    if top_250:
        pieces.append(f"top250={top_250}")
    if top_share is not None:
        pieces.append(f"top holder {float(top_share):.0%}")
    if median_pnl is not None:
        pieces.append(f"median PnL {float(median_pnl):+.0f}%")
    flags = quality.get("flags") or []
    if flags:
        pieces.append("; ".join(flags[:2]))
    return ", ".join(pieces)


def quality_label_text(quality: dict[str, Any]) -> str:
    return str(quality.get("label", "unknown"))


def quality_depth_text(quality: dict[str, Any]) -> str:
    pieces: list[str] = []
    top_250 = quality.get("top_250_holders")
    top_share = quality.get("top_holder_value_share")
    median_pnl = quality.get("median_percent_pnl")
    if top_250:
        pieces.append(f"top250={top_250}")
    if top_share is not None:
        pieces.append(f"top holder {float(top_share):.0%}")
    if median_pnl is not None:
        pieces.append(f"median PnL {float(median_pnl):+.0f}%")
    return ", ".join(pieces) if pieces else "not available"


def quality_flags_text(quality: dict[str, Any]) -> str:
    flags = quality.get("flags") or []
    return "; ".join(flags[:2])


def market_url(position: dict[str, Any]) -> str:
    slug = position.get("slug")
    if slug:
        return f"https://polymarket.com/market/{slug}"
    return "not available"


def badge(label: str, tone: str) -> str:
    colors = {
        "good": ("#ecfdf3", "#027a48"),
        "bad": ("#fef3f2", "#b42318"),
        "warn": ("#fffaeb", "#b54708"),
        "action": ("#eff6ff", "#175cd3"),
        "neutral": ("#f2f4f7", "#475467"),
    }
    background, color = colors.get(tone, colors["neutral"])
    return (
        f"<span style=\"display:inline-block;border-radius:999px;padding:3px 8px;"
        f"background:{background};color:{color};font-size:11px;font-weight:700;\">"
        f"{escape(label or 'watch')}</span>"
    )


def empty_state(message: str) -> str:
    return (
        "<div style=\"border:1px dashed #cbd5e1;border-radius:8px;padding:12px;"
        "color:#667085;background:#f8fafc;font-size:13px;\">"
        f"{escape(message)}</div>"
    )


def card(content: str, padding: int = 16) -> str:
    return (
        f"<div style=\"background:#ffffff;border:1px solid #dbe3ef;border-radius:10px;"
        f"padding:{padding}px;margin:0 0 14px;box-shadow:0 1px 2px rgba(16,24,40,.04);\">"
        f"{content}</div>"
    )


def money(value: Any) -> str:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = 0.0
    return f"${parsed:,.0f}"


def count_label(count: int, singular: str) -> str:
    suffix = "" if count == 1 else "s"
    return f"{count} {singular}{suffix}"


def escape(value: str) -> str:
    return html.escape(value, quote=False)


def escape_attr(value: str) -> str:
    return html.escape(value, quote=True)


if __name__ == "__main__":
    main()
