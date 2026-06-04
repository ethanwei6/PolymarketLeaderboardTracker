import os
from typing import Optional

from pydantic import BaseModel, Field


def _env_int(name: str, default: int, minimum: Optional[int] = None) -> int:
    raw = os.getenv(name)
    parsed = default
    if raw is not None:
        try:
            parsed = int(raw)
        except ValueError:
            parsed = default
    if minimum is not None:
        return max(parsed, minimum)
    return parsed


class Settings(BaseModel):
    app_name: str = os.getenv("APP_NAME", "Polymarket Top Trader Intelligence API")
    database_path: str = os.getenv("DATABASE_PATH", "data/arb_research.db")
    polymarket_data_api_base: str = os.getenv(
        "POLYMARKET_DATA_API_BASE", "https://data-api.polymarket.com"
    )
    leaderboard_limit: int = _env_int("LEADERBOARD_LIMIT", 500, minimum=1)
    max_leaderboard_scan: int = _env_int("MAX_LEADERBOARD_SCAN", 500, minimum=1)
    leaderboard_batch_size: int = _env_int("LEADERBOARD_BATCH_SIZE", 50, minimum=1)
    target_shared_positions: int = _env_int("TARGET_SHARED_POSITIONS", 25, minimum=1)
    min_shared_holders: int = _env_int("MIN_SHARED_HOLDERS", 5, minimum=2)
    position_limit_per_trader: int = _env_int("POSITION_LIMIT_PER_TRADER", 100, minimum=1)
    min_potential_return_bps: int = _env_int("MIN_POTENTIAL_RETURN_BPS", 500, minimum=0)
    min_position_current_value: int = _env_int("MIN_POSITION_CURRENT_VALUE", 1000, minimum=0)
    max_actionable_price_bps: int = _env_int("MAX_ACTIONABLE_PRICE_BPS", 9500, minimum=1)
    min_actionable_price_bps: int = _env_int("MIN_ACTIONABLE_PRICE_BPS", 100, minimum=0)
    leaderboard_category: str = os.getenv("LEADERBOARD_CATEGORY", "OVERALL")
    leaderboard_time_period: str = os.getenv("LEADERBOARD_TIME_PERIOD", "MONTH")
    leaderboard_order_by: str = os.getenv("LEADERBOARD_ORDER_BY", "PNL")
    concurrent_position_workers: int = _env_int("POSITION_WORKERS", 20, minimum=1)
    request_timeout_seconds: int = _env_int("REQUEST_TIMEOUT_SECONDS", 15, minimum=1)
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )


settings = Settings()
