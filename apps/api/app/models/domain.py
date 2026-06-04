from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class MarketCategory(str, Enum):
    POLITICS = "politics"
    SPORTS = "sports"
    CRYPTO = "crypto"
    CULTURE = "culture"
    FINANCE = "finance"
    ECONOMICS = "economics"
    TECH = "tech"
    WEATHER = "weather"
    MENTIONS = "mentions"
    UNKNOWN = "unknown"


class LeaderboardOrderBy(str, Enum):
    PNL = "PNL"
    VOL = "VOL"


class LeaderboardTimePeriod(str, Enum):
    DAY = "DAY"
    WEEK = "WEEK"
    MONTH = "MONTH"
    ALL = "ALL"


class DataSource(str, Enum):
    LIVE = "live"


class LeaderboardConfig(BaseModel):
    limit: int = Field(ge=1)
    category: str
    time_period: LeaderboardTimePeriod
    order_by: LeaderboardOrderBy


class TraderProfile(BaseModel):
    rank: int = Field(ge=1)
    proxy_wallet: str
    user_name: str
    pnl: float
    volume: float
    profile_image: Optional[str] = None
    x_username: Optional[str] = None
    verified_badge: bool = False


class TraderPosition(BaseModel):
    id: str
    proxy_wallet: str
    condition_id: str
    slug: Optional[str] = None
    title: str
    event_slug: Optional[str] = None
    outcome: str
    size: float
    average_price: float
    current_price: float
    current_value: float
    cash_pnl: float
    percent_pnl: float
    potential_return: float
    redeemable: bool = False
    mergeable: bool = False
    end_date: Optional[datetime] = None
    icon: Optional[str] = None
    category: MarketCategory = MarketCategory.UNKNOWN


class TraderSummary(BaseModel):
    trader: TraderProfile
    open_position_count: int = Field(ge=0)
    total_current_value: float
    total_cash_pnl: float
    top_positions: list[TraderPosition]


class ConsensusHolder(BaseModel):
    proxy_wallet: str
    user_name: str
    rank: int = Field(ge=1)
    leaderboard_pnl: float
    leaderboard_volume: float
    verified_badge: bool = False
    current_value: float
    size: float
    average_price: float
    current_price: float
    cash_pnl: float
    percent_pnl: float


class ConsensusPosition(BaseModel):
    id: str
    condition_id: str
    title: str
    slug: Optional[str] = None
    event_slug: Optional[str] = None
    outcome: str
    category: MarketCategory
    holder_count: int = Field(ge=0)
    holder_ratio: float = Field(ge=0, le=1)
    weighted_holder_score: float = Field(ge=0)
    total_current_value: float
    total_size: float
    average_price: float
    current_price: float
    potential_return: float
    average_percent_pnl: float
    smart_money_score: float = Field(ge=0)
    top_trader_weight_share: float = Field(ge=0, le=1)
    sample_traders: list[str]
    holders: list[ConsensusHolder] = Field(default_factory=list)


class DashboardStats(BaseModel):
    tracked_traders: int
    traders_with_positions: int
    total_positions: int
    unique_consensus_positions: int
    total_current_value: float
    average_positions_per_trader: float


class DashboardSnapshot(BaseModel):
    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    source: DataSource
    leaderboard: LeaderboardConfig
    stats: DashboardStats
    traders: list[TraderSummary]
    consensus_positions: list[ConsensusPosition]
    warnings: list[str]


class ScanResponse(BaseModel):
    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    tracked_traders: int
    total_positions: int
    consensus_positions: int
    source: DataSource
