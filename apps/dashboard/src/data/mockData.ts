export type MarketCategory =
  | "politics"
  | "sports"
  | "crypto"
  | "culture"
  | "finance"
  | "economics"
  | "tech"
  | "weather"
  | "mentions"
  | "unknown";

export type SnapshotResponse = {
  generated_at: string;
  source: "live";
  leaderboard: {
    limit: number;
    category: string;
    time_period: "DAY" | "WEEK" | "MONTH" | "ALL";
    order_by: "PNL" | "VOL";
  };
  stats: {
    tracked_traders: number;
    traders_with_positions: number;
    total_positions: number;
    unique_consensus_positions: number;
    total_current_value: number;
    average_positions_per_trader: number;
  };
  traders: Array<{
    trader: {
      rank: number;
      proxy_wallet: string;
      user_name: string;
      pnl: number;
      volume: number;
      x_username?: string | null;
      verified_badge: boolean;
    };
    open_position_count: number;
    total_current_value: number;
    total_cash_pnl: number;
    top_positions: Array<{
      id: string;
      title: string;
      outcome: string;
      current_value: number;
      percent_pnl: number;
      potential_return: number;
      category: MarketCategory;
    }>;
  }>;
  consensus_positions: Array<{
    id: string;
    title: string;
    outcome: string;
    category: MarketCategory;
    holder_count: number;
    holder_ratio: number;
    weighted_holder_score: number;
    total_current_value: number;
    total_size: number;
    average_price: number;
    current_price: number;
    potential_return: number;
    average_percent_pnl: number;
    smart_money_score: number;
    top_trader_weight_share: number;
    sample_traders: string[];
    holders?: Array<{
      proxy_wallet: string;
      user_name: string;
      rank: number;
      leaderboard_pnl: number;
      leaderboard_volume: number;
      verified_badge: boolean;
      current_value: number;
      size: number;
      average_price: number;
      current_price: number;
      cash_pnl: number;
      percent_pnl: number;
    }>;
  }>;
  warnings: string[];
};
