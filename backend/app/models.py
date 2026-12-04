"""Frozen Pydantic v2 domain models and API schemas for AI Trader Bot."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class MarketType(str, Enum):
    """Supported asset market classifications."""

    CRYPTO = "crypto"
    B3_STOCK = "b3_stock"
    US_STOCK = "us_stock"


class OrderSide(str, Enum):
    """Order direction."""

    BUY = "buy"
    SELL = "sell"


class SignalAction(str, Enum):
    """Trading signal action produced by agents."""

    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"


class BrokerMode(str, Enum):
    """Execution broker / environment mode."""

    PAPER = "paper"
    TORO_DEMO = "toro_demo"
    TORO_LIVE = "toro_live"
    B3_MT5_DEMO = "b3_mt5_demo"
    B3_MT5_LIVE = "b3_mt5_live"
    MERCADOBITCOIN_LIVE = "mercadobitcoin_live"
    FOXBIT_LIVE = "foxbit_live"
    BINANCE_TESTNET = "binance_testnet"
    BINANCE_LIVE = "binance_live"
    OKX_DEMO = "okx_demo"
    OKX_LIVE = "okx_live"
    BYBIT_TESTNET = "bybit_testnet"
    BYBIT_LIVE = "bybit_live"
    KRAKEN_LIVE = "kraken_live"


LIVE_BROKER_MODES: frozenset[BrokerMode] = frozenset(
    {
        BrokerMode.TORO_LIVE,
        BrokerMode.B3_MT5_LIVE,
        BrokerMode.MERCADOBITCOIN_LIVE,
        BrokerMode.FOXBIT_LIVE,
        BrokerMode.BINANCE_LIVE,
        BrokerMode.BYBIT_LIVE,
        BrokerMode.OKX_LIVE,
        BrokerMode.KRAKEN_LIVE,
    }
)


class Candle(BaseModel):
    """OHLCV candlestick bar."""

    model_config = ConfigDict(use_enum_values=False)

    symbol: str = Field(..., min_length=1, examples=["BTC/USDT", "AAPL"])
    market: MarketType
    timeframe: str = Field(default="15m", min_length=1, examples=["1m", "5m", "15m", "1h", "1d"])
    timestamp: datetime
    open: float = Field(..., gt=0)
    high: float = Field(..., gt=0)
    low: float = Field(..., gt=0)
    close: float = Field(..., gt=0)
    volume: float = Field(..., ge=0)


class Quote(BaseModel):
    """Latest market price snapshot for a symbol."""

    symbol: str = Field(..., min_length=1, examples=["BTC/USDT", "AAPL"])
    market: MarketType
    price: float = Field(..., gt=0)
    bid: Optional[float] = Field(default=None, gt=0)
    ask: Optional[float] = Field(default=None, gt=0)
    change_24h_pct: float = 0.0
    volume_24h: float = Field(default=0.0, ge=0)
    timestamp: datetime
    source: str = "market"


class Position(BaseModel):
    """Open portfolio position."""

    symbol: str = Field(..., min_length=1)
    market: MarketType
    side: OrderSide = OrderSide.BUY
    quantity: float = Field(..., gt=0)
    avg_entry_price: float = Field(..., gt=0)
    current_price: float = Field(..., gt=0)
    market_value: float = Field(..., ge=0)
    cost_basis: float = Field(..., ge=0)
    unrealized_pnl: float
    unrealized_pnl_pct: float
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)
    broker: BrokerMode = BrokerMode.PAPER
    opened_at: datetime
    updated_at: datetime


class TradeRecord(BaseModel):
    """Executed trade / fill record."""

    id: str = Field(..., min_length=1)
    symbol: str = Field(..., min_length=1)
    market: MarketType
    side: OrderSide
    quantity: float = Field(..., gt=0)
    price: float = Field(..., gt=0)
    notional: float = Field(..., ge=0)
    fee: float = Field(default=0.0, ge=0)
    slippage: float = Field(default=0.0, ge=0)
    realized_pnl: Optional[float] = None
    broker: BrokerMode = BrokerMode.PAPER
    order_id: Optional[str] = None
    signal_id: Optional[str] = None
    is_manual: bool = False
    reasoning: str = ""
    executed_at: datetime


class AgentVote(BaseModel):
    """Individual analytical agent vote contributing to consensus."""

    agent_name: str = Field(..., min_length=1)
    action: SignalAction
    confidence: float = Field(..., ge=0.0, le=1.0)
    weight: float = Field(default=1.0, ge=0.0)
    reasoning: str = ""
    indicators: dict[str, float] = Field(default_factory=dict)


class ConsensusSignal(BaseModel):
    """Aggregated multi-agent decision for a symbol."""

    id: str = Field(..., min_length=1)
    symbol: str = Field(..., min_length=1)
    market: MarketType
    action: SignalAction
    confidence: float = Field(..., ge=0.0, le=1.0)
    price_at_signal: float = Field(..., gt=0)
    target_quantity: Optional[float] = Field(default=None, ge=0)
    stop_loss: Optional[float] = Field(default=None, gt=0)
    take_profit: Optional[float] = Field(default=None, gt=0)
    votes: list[AgentVote] = Field(default_factory=list)
    risk_approved: bool = True
    risk_rejection_reason: Optional[str] = None
    executed: bool = False
    reasoning_summary: str = ""
    created_at: datetime


class RiskConfig(BaseModel):
    """Quantitative risk management and circuit-breaker parameters."""

    max_position_pct: float = Field(default=0.15, ge=0.01, le=1.0)
    max_total_exposure_pct: float = Field(default=0.80, ge=0.05, le=1.0)
    max_daily_loss_pct: float = Field(default=0.05, ge=0.005, le=0.50)
    max_drawdown_pct: float = Field(default=0.15, ge=0.01, le=0.80)
    max_open_positions: int = Field(default=8, ge=1, le=50)
    stop_loss_pct: float = Field(default=0.03, ge=0.002, le=0.50)
    take_profit_pct: float = Field(default=0.06, ge=0.005, le=2.0)
    min_signal_confidence: float = Field(default=0.60, ge=0.10, le=1.0)
    cooldown_seconds: int = Field(default=300, ge=0, le=86400)


class WatchlistItem(BaseModel):
    """Watched trading instrument configuration."""

    symbol: str = Field(..., min_length=1)
    market: MarketType
    enabled: bool = True
    timeframe: str = Field(default="15m", min_length=1)
    max_allocation_pct: Optional[float] = Field(default=None, ge=0.01, le=1.0)


class BotConfig(BaseModel):
    """Full runtime configuration for the trading bot."""

    broker: BrokerMode = BrokerMode.PAPER
    live_trading_enabled: bool = False
    tick_interval_seconds: int = Field(default=60, ge=5, le=3600)
    use_llm_agent: bool = False
    llm_model: Optional[str] = None
    paper_initial_capital: float = Field(default=100000.0, gt=0)
    watchlist: list[WatchlistItem] = Field(default_factory=list)
    risk: RiskConfig = Field(default_factory=RiskConfig)


class ProfitPoint(BaseModel):
    """Time-series equity and PnL snapshot."""

    timestamp: datetime
    equity: float
    cash: float
    positions_value: float
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    total_pnl_pct: float
    drawdown_pct: float = Field(default=0.0, ge=0.0)


class DashboardSummary(BaseModel):
    """Aggregated portfolio, bot status, and recent activity snapshot."""

    bot_running: bool
    kill_switch_active: bool
    broker: BrokerMode
    live_trading_enabled: bool
    initial_capital: float
    cash_balance: float
    positions_value: float
    total_equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    total_pnl_pct: float
    daily_pnl: float
    daily_pnl_pct: float
    max_drawdown_pct: float
    win_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    total_trades: int = Field(default=0, ge=0)
    open_positions_count: int = Field(default=0, ge=0)
    last_tick_at: Optional[datetime] = None
    positions: list[Position] = Field(default_factory=list)
    recent_signals: list[ConsensusSignal] = Field(default_factory=list)
    recent_trades: list[TradeRecord] = Field(default_factory=list)
    quotes: list[Quote] = Field(default_factory=list)
    updated_at: datetime


class ManualOrderRequest(BaseModel):
    """Client request to place an immediate manual market order."""

    symbol: str = Field(..., min_length=1)
    market: MarketType
    side: OrderSide
    quantity: Optional[float] = Field(default=None, gt=0)
    notional_usd: Optional[float] = Field(default=None, gt=0)
    stop_loss_pct: Optional[float] = Field(default=None, gt=0, le=0.50)
    take_profit_pct: Optional[float] = Field(default=None, gt=0, le=2.0)
    reason: str = "Manual order from client"

    @model_validator(mode="after")
    def validate_sizing(self) -> "ManualOrderRequest":
        """Ensure either quantity or notional_usd is provided."""
        if self.quantity is None and self.notional_usd is None:
            raise ValueError("Either 'quantity' or 'notional_usd' must be provided.")
        return self


class ManualOrderResponse(BaseModel):
    """Result of executing or rejecting a manual order."""

    accepted: bool
    trade: Optional[TradeRecord] = None
    position: Optional[Position] = None
    message: str


class BacktestRequest(BaseModel):
    """Parameters to simulate the multi-agent strategy on historical candles."""

    symbol: str = Field(..., min_length=1)
    market: MarketType
    timeframe: str = Field(default="1h", min_length=1)
    lookback_days: int = Field(default=90, ge=7, le=730)
    initial_capital: float = Field(default=100000.0, gt=0)
    fee_rate: float = Field(default=0.001, ge=0.0, le=0.05)
    slippage_rate: float = Field(default=0.0005, ge=0.0, le=0.05)
    risk: Optional[RiskConfig] = None


class BacktestResult(BaseModel):
    """Summary metrics, equity curve, and simulated trades from a backtest."""

    symbol: str
    market: MarketType
    timeframe: str
    start_at: datetime
    end_at: datetime
    initial_capital: float
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    win_rate: float = Field(ge=0.0, le=1.0)
    total_trades: int = Field(ge=0)
    profit_factor: float = Field(ge=0.0)
    equity_curve: list[ProfitPoint] = Field(default_factory=list)
    trades: list[TradeRecord] = Field(default_factory=list)


class BotEvent(BaseModel):
    """Real-time event payload streamed over WebSocket /ws/live."""

    event_type: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=utc_now)
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class HealthResponse(BaseModel):
    """Service health check payload."""

    status: str = "ok"
    version: str
    broker: BrokerMode
    bot_running: bool
    kill_switch_active: bool
    database_ok: bool
    timestamp: datetime = Field(default_factory=utc_now)


class BotStatusResponse(BaseModel):
    """Bot lifecycle state response for start/stop/kill-switch actions."""

    running: bool
    kill_switch_active: bool
    broker: BrokerMode
    tick_count: int = Field(default=0, ge=0)
    last_tick_at: Optional[datetime] = None
    message: str = ""
    timestamp: datetime = Field(default_factory=utc_now)


class TickResponse(BaseModel):
    """Summary of a single bot decision/execution cycle."""

    tick_at: datetime
    quotes_updated: int = Field(default=0, ge=0)
    signals_generated: int = Field(default=0, ge=0)
    trades_executed: int = Field(default=0, ge=0)
    signals: list[ConsensusSignal] = Field(default_factory=list)
    trades: list[TradeRecord] = Field(default_factory=list)
    message: str = ""


class KillSwitchRequest(BaseModel):
    """Request payload for activating or resetting the emergency kill switch."""

    activate: bool = True
    close_all_positions: bool = True
    reason: str = "Emergency kill switch triggered"


class KillSwitchResponse(BotStatusResponse):
    """Response after triggering or clearing the kill switch."""

    closed_symbols: list[str] = Field(default_factory=list)


class ClosePositionRequest(BaseModel):
    """Optional request body when closing an open position."""

    market: Optional[MarketType] = None
    reason: str = "Manual position close"


class ClosePositionResponse(BaseModel):
    """Result of closing an open position."""

    symbol: str
    closed: bool
    trade: Optional[TradeRecord] = None
    message: str


class ResetPaperRequest(BaseModel):
    """Optional parameters for resetting the paper trading portfolio."""

    initial_capital: Optional[float] = Field(default=None, gt=0)


class ResetPaperResponse(BaseModel):
    """Result of resetting the paper trading account."""

    reset: bool
    initial_capital: float
    cash_balance: float
    message: str
    timestamp: datetime = Field(default_factory=utc_now)


class BrokerInfo(BaseModel):
    """Public metadata and configuration status for a supported broker provider."""

    provider: str
    display_name: str
    modes: list[BrokerMode]
    supported_markets: list[MarketType]
    configured_testnet: bool
    configured_live: bool
    masked_api_key_testnet: Optional[str] = None
    masked_api_key_live: Optional[str] = None
    base_url_testnet: Optional[str] = None
    base_url_live: Optional[str] = None
    requires_passphrase: bool = False
    notes: str = ""


class BrokerCredentialsInput(BaseModel):
    """Encrypted credential payload submitted for a broker provider."""

    api_key: str = Field(..., min_length=4)
    api_secret: str = Field(..., min_length=4)
    passphrase: Optional[str] = None
    is_testnet: bool = True
    base_url: Optional[str] = None


class BrokerTestRequest(BaseModel):
    """Request to test public reachability and authentication for a broker mode."""

    mode: BrokerMode


class BrokerTestResponse(BaseModel):
    """Result of testing connectivity, authentication, and geo-restrictions."""

    provider: str
    mode: BrokerMode
    reachable: bool
    authenticated: bool
    latency_ms: float
    balance_summary: dict[str, float] = Field(default_factory=dict)
    geo_restricted: bool = False
    message: str = ""


__all__ = [
    "AgentVote",
    "BacktestRequest",
    "BacktestResult",
    "BotConfig",
    "BotEvent",
    "BotStatusResponse",
    "BrokerCredentialsInput",
    "BrokerInfo",
    "BrokerMode",
    "BrokerTestRequest",
    "BrokerTestResponse",
    "Candle",
    "ClosePositionRequest",
    "ClosePositionResponse",
    "ConsensusSignal",
    "DashboardSummary",
    "HealthResponse",
    "KillSwitchRequest",
    "KillSwitchResponse",
    "LIVE_BROKER_MODES",
    "ManualOrderRequest",
    "ManualOrderResponse",
    "MarketType",
    "OrderSide",
    "Position",
    "ProfitPoint",
    "Quote",
    "ResetPaperRequest",
    "ResetPaperResponse",
    "RiskConfig",
    "SignalAction",
    "TickResponse",
    "TradeRecord",
    "WatchlistItem",
    "utc_now",
]
