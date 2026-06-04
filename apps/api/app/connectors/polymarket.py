from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Optional
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.connectors.base import Connector
from app.core.config import settings
from app.models.domain import (
    LeaderboardConfig,
    LeaderboardOrderBy,
    LeaderboardTimePeriod,
    MarketCategory,
    TraderPosition,
    TraderProfile,
)


DEFAULT_HEADERS = {
    "Accept": "application/json",
    "Origin": "https://polymarket.com",
    "Referer": "https://polymarket.com/",
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
}


class PolymarketLeaderboardConnector(Connector[list[TraderProfile]]):
    def fetch(self) -> list[TraderProfile]:
        remaining = settings.leaderboard_limit
        offset = 0
        traders: list[TraderProfile] = []

        while remaining > 0:
            batch_size = min(remaining, 50)
            payload = self._get_json(
                f"{settings.polymarket_data_api_base}/v1/leaderboard",
                {
                    "category": settings.leaderboard_category,
                    "timePeriod": settings.leaderboard_time_period,
                    "orderBy": settings.leaderboard_order_by,
                    "limit": batch_size,
                    "offset": offset,
                },
            )
            rows = payload if isinstance(payload, list) else []
            if not rows:
                break

            for row in rows:
                wallet = str(row.get("proxyWallet", "")).strip()
                if not wallet.startswith("0x"):
                    continue
                traders.append(
                    TraderProfile(
                        rank=self._safe_int(row.get("rank"), len(traders) + 1),
                        proxy_wallet=wallet.lower(),
                        user_name=str(row.get("userName") or wallet),
                        pnl=self._safe_float(row.get("pnl")),
                        volume=self._safe_float(row.get("vol")),
                        profile_image=self._safe_optional_str(row.get("profileImage")),
                        x_username=self._safe_optional_str(row.get("xUsername")),
                        verified_badge=bool(row.get("verifiedBadge", False)),
                    )
                )

            remaining -= len(rows)
            offset += len(rows)
            if len(rows) < batch_size:
                break

        return traders

    def fetch_page(
        self,
        limit: int,
        offset: int,
        time_period: Optional[str] = None,
        order_by: Optional[str] = None,
        category: Optional[str] = None,
    ) -> list[TraderProfile]:
        payload = self._get_json(
            f"{settings.polymarket_data_api_base}/v1/leaderboard",
            {
                "category": category or settings.leaderboard_category,
                "timePeriod": time_period or settings.leaderboard_time_period,
                "orderBy": order_by or settings.leaderboard_order_by,
                "limit": min(limit, 50),
                "offset": offset,
            },
        )
        rows = payload if isinstance(payload, list) else []
        traders: list[TraderProfile] = []
        for row in rows:
            wallet = str(row.get("proxyWallet", "")).strip()
            if not wallet.startswith("0x"):
                continue
            traders.append(
                TraderProfile(
                    rank=self._safe_int(row.get("rank"), offset + len(traders) + 1),
                    proxy_wallet=wallet.lower(),
                    user_name=str(row.get("userName") or wallet),
                    pnl=self._safe_float(row.get("pnl")),
                    volume=self._safe_float(row.get("vol")),
                    profile_image=self._safe_optional_str(row.get("profileImage")),
                    x_username=self._safe_optional_str(row.get("xUsername")),
                    verified_badge=bool(row.get("verifiedBadge", False)),
                )
            )
        return traders

    def config(self) -> LeaderboardConfig:
        return LeaderboardConfig(
            limit=settings.leaderboard_limit,
            category=settings.leaderboard_category,
            time_period=LeaderboardTimePeriod(settings.leaderboard_time_period),
            order_by=LeaderboardOrderBy(settings.leaderboard_order_by),
        )

    def _get_json(self, url: str, params: dict[str, Any]) -> Any:
        return _request_json(url, params)

    def _safe_float(self, value: Any, default: float = 0.0) -> float:
        try:
            if value in (None, ""):
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    def _safe_int(self, value: Any, default: int) -> int:
        try:
            if value in (None, ""):
                return default
            return int(value)
        except (TypeError, ValueError):
            return default

    def _safe_optional_str(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        return str(value)


class PolymarketPositionsConnector:
    def fetch_for_user(self, wallet: str) -> list[TraderPosition]:
        limit = min(settings.position_limit_per_trader, 100)
        payload = self._get_json(
            f"{settings.polymarket_data_api_base}/positions",
            {
                "user": wallet,
                "limit": limit,
                "offset": 0,
                "sortBy": "CURRENT",
                "sortDirection": "DESC",
                "sizeThreshold": 1,
            },
        )
        rows = payload if isinstance(payload, list) else []
        positions = [
            self._normalize_position(wallet, row)
            for row in rows
            if isinstance(row, dict)
        ]
        return sorted(positions, key=lambda position: position.current_value, reverse=True)

    def _normalize_position(self, wallet: str, row: dict[str, Any]) -> TraderPosition:
        title = self._safe_str(row.get("title"), "Unknown market")
        outcome = self._safe_str(row.get("outcome"), "Unknown outcome")
        condition_id = self._safe_str(
            row.get("conditionId") or row.get("condition_id"), "unknown"
        )
        category = self._infer_category(title, self._safe_optional_str(row.get("eventSlug")))
        end_date = self._parse_date(row.get("endDate"))
        current_price = self._safe_float(row.get("curPrice"))

        return TraderPosition(
            id=f"{wallet}:{condition_id}:{outcome}",
            proxy_wallet=wallet.lower(),
            condition_id=condition_id,
            slug=self._safe_optional_str(row.get("slug")),
            title=title,
            event_slug=self._safe_optional_str(row.get("eventSlug")),
            outcome=outcome,
            size=self._safe_float(row.get("size")),
            average_price=self._safe_float(row.get("avgPrice")),
            current_price=current_price,
            current_value=self._safe_float(row.get("currentValue")),
            cash_pnl=self._safe_float(row.get("cashPnl")),
            percent_pnl=self._safe_float(row.get("percentPnl")),
            potential_return=self._potential_return(current_price),
            redeemable=bool(row.get("redeemable", False)),
            mergeable=bool(row.get("mergeable", False)),
            end_date=end_date,
            icon=self._safe_optional_str(row.get("icon")),
            category=category,
        )

    def _infer_category(self, title: str, event_slug: Optional[str]) -> MarketCategory:
        haystack = f"{title} {event_slug or ''}".lower()
        normalized = re.sub(r"[^a-z0-9&+]+", " ", haystack)
        tokens = set(normalized.split())

        def has_token(*needles: str) -> bool:
            return any(needle in tokens for needle in needles)

        def has_phrase(*needles: str) -> bool:
            return any(needle in normalized for needle in needles)

        if has_token("election", "president", "senate", "governor", "vote"):
            return MarketCategory.POLITICS
        if has_token("btc", "bitcoin", "eth", "ethereum", "crypto", "solana"):
            return MarketCategory.CRYPTO
        if has_token("vs", "fc", "mlb", "nba", "nhl", "nfl", "tennis", "fifa") or has_phrase("world cup"):
            return MarketCategory.SPORTS
        if has_token("fed", "inflation", "gdp", "recession"):
            return MarketCategory.ECONOMICS
        if has_token("stock", "earnings", "nasdaq") or "s&p" in haystack:
            return MarketCategory.FINANCE
        if has_token("ai", "openai", "apple", "tesla", "google", "xai"):
            return MarketCategory.TECH
        return MarketCategory.UNKNOWN

    def _get_json(self, url: str, params: dict[str, Any]) -> Any:
        return _request_json(url, params)

    def _safe_float(self, value: Any, default: float = 0.0) -> float:
        try:
            if value in (None, ""):
                return default
            return float(value)
        except (TypeError, ValueError):
            return default

    def _safe_str(self, value: Any, default: str) -> str:
        if value in (None, ""):
            return default
        return str(value)

    def _safe_optional_str(self, value: Any) -> Optional[str]:
        if value in (None, ""):
            return None
        return str(value)

    def _potential_return(self, current_price: float) -> float:
        if current_price <= 0:
            return 0.0
        return max((1.0 / current_price) - 1.0, 0.0)

    def _parse_date(self, value: Any) -> Optional[datetime]:
        if not isinstance(value, str) or not value:
            return None
        try:
            if value.endswith("Z"):
                return datetime.fromisoformat(value.replace("Z", "+00:00"))
            return datetime.fromisoformat(value)
        except ValueError:
            return None


def _request_json(url: str, params: dict[str, Any]) -> Any:
    query = urlencode(params)
    request_url = f"{url}?{query}"
    retries = 3
    last_error: Optional[Exception] = None

    for attempt in range(1, retries + 1):
        try:
            request = Request(request_url, headers=DEFAULT_HEADERS)
            with urlopen(request, timeout=settings.request_timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            last_error = exc
            # Cloudflare can intermittently return 403/429; backoff and retry.
            if exc.code in (403, 429) and attempt < retries:
                time.sleep(0.6 * attempt)
                continue
            raise
        except URLError as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(0.6 * attempt)
                continue
            raise

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"Failed to fetch {request_url}")
