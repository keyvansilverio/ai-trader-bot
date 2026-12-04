# AI Trader Bot — Frozen API Contract (v0.1.0)

> **FROZEN CONTRACT**: All backend routes and Flutter/Android client models MUST conform strictly to the schemas, field names, enum values, status codes, and WebSocket event payloads defined in this document and in [`backend/app/models.py`](../backend/app/models.py).

## 1. Base URL, Serialization & Authentication

- **Base URL (local dev)**: `http://localhost:8000` (or `http://<mac-lan-ip>:8000` from Samsung Tab S8+ on LAN)
- **WebSocket URL**: `ws://<host>:8000/ws/live`
- **Content-Type**: `application/json; charset=utf-8`
- **Timestamps**: ISO-8601 UTC strings (e.g. `"2026-12-04T18:00:00Z"`).
- **Authentication**:
  - When `APP_API_TOKEN` is **empty** (default in `.env.example`), authentication is disabled for local LAN convenience.
  - When `APP_API_TOKEN` is **non-empty**, all `/api/*` endpoints **except** `GET /api/health` require header:
    `Authorization: Bearer <APP_API_TOKEN>`
  - WebSocket `/ws/live` accepts `?token=<APP_API_TOKEN>` query parameter (or `Authorization: Bearer <APP_API_TOKEN>` header).
  - Unauthorized requests return `401 Unauthorized`:
    ```json
    {"detail": "Invalid or missing API token"}
    ```

### Standard Error Response

All `4xx` / `5xx` errors use FastAPI's standard JSON shape:
```json
{
  "detail": "Human-readable error description"
}
```

### Symbol Normalization Note

- Crypto symbols use slash notation: `"BTC/USDT"`, `"ETH/USDT"`, `"SOL/USDT"`.
- US stock symbols use uppercase tickers: `"AAPL"`, `"NVDA"`, `"MSFT"`, `"SPY"`.
- For path parameters such as `POST /api/positions/{symbol}/close`, the backend MUST accept both URL-encoded slashes (`BTC%2FUSDT`), raw path capture (`{symbol:path}`), and dash-delimited crypto notation (`BTC-USDT` normalized to `BTC/USDT`).

---

## 2. Shared Enums (`backend/app/models.py`)

| Enum | Allowed String Values |
|---|---|
| `MarketType` | `"crypto"`, `"b3_stock"`, `"us_stock"` |
| `OrderSide` | `"buy"`, `"sell"` |
| `SignalAction` | `"buy"`, `"sell"`, `"hold"` |
| `BrokerMode` | `"paper"`, `"toro_demo"`, `"toro_live"`, `"b3_mt5_demo"`, `"b3_mt5_live"`, `"mercadobitcoin_live"`, `"foxbit_live"`, `"binance_testnet"`, `"binance_live"`, `"okx_demo"`, `"okx_live"`, `"bybit_testnet"`, `"bybit_live"`, `"kraken_live"` |

---

## 3. REST Endpoints

### 3.1 `GET /api/health`

Unauthenticated health and readiness check.

- **Response `200 OK`** (`HealthResponse`):
```json
{
  "status": "ok",
  "version": "0.1.0",
  "broker": "paper",
  "bot_running": false,
  "kill_switch_active": false,
  "database_ok": true,
  "timestamp": "2026-12-04T18:00:00Z"
}
```

---

### 3.2 `GET /api/dashboard`

Returns the complete portfolio, PnL, open positions, recent signals, recent trades, and latest quotes in one payload.

- **Query Parameters**:
  - `signals_limit` (`int`, optional, default `10`, min `1`, max `100`)
  - `trades_limit` (`int`, optional, default `10`, min `1`, max `100`)
- **Response `200 OK`** (`DashboardSummary`):
```json
{
  "bot_running": true,
  "kill_switch_active": false,
  "broker": "paper",
  "live_trading_enabled": false,
  "initial_capital": 100000.0,
  "cash_balance": 84250.5,
  "positions_value": 16120.0,
  "total_equity": 100370.5,
  "realized_pnl": 120.5,
  "unrealized_pnl": 250.0,
  "total_pnl": 370.5,
  "total_pnl_pct": 0.3705,
  "daily_pnl": 370.5,
  "daily_pnl_pct": 0.3705,
  "max_drawdown_pct": 0.42,
  "win_rate": 0.6667,
  "total_trades": 6,
  "open_positions_count": 2,
  "last_tick_at": "2026-12-04T18:00:00Z",
  "positions": [
    {
      "symbol": "BTC/USDT",
      "market": "crypto",
      "side": "buy",
      "quantity": 0.1,
      "avg_entry_price": 95000.0,
      "current_price": 96500.0,
      "market_value": 9650.0,
      "cost_basis": 9500.0,
      "unrealized_pnl": 150.0,
      "unrealized_pnl_pct": 1.5789,
      "stop_loss": 92150.0,
      "take_profit": 100700.0,
      "broker": "paper",
      "opened_at": "2026-12-04T17:00:00Z",
      "updated_at": "2026-12-04T18:00:00Z"
    }
  ],
  "recent_signals": [],
  "recent_trades": [],
  "quotes": [],
  "updated_at": "2026-12-04T18:00:00Z"
}
```

---

### 3.3 `GET /api/positions`

Lists all currently open positions.

- **Query Parameters**:
  - `market` (`MarketType`, optional): filter by `"crypto"` or `"us_stock"`.
- **Response `200 OK`** (`list[Position]`):
```json
[
  {
    "symbol": "BTC/USDT",
    "market": "crypto",
    "side": "buy",
    "quantity": 0.1,
    "avg_entry_price": 95000.0,
    "current_price": 96500.0,
    "market_value": 9650.0,
    "cost_basis": 9500.0,
    "unrealized_pnl": 150.0,
    "unrealized_pnl_pct": 1.5789,
    "stop_loss": 92150.0,
    "take_profit": 100700.0,
    "broker": "paper",
    "opened_at": "2026-12-04T17:00:00Z",
    "updated_at": "2026-12-04T18:00:00Z"
  }
]
```

---

### 3.4 `POST /api/positions/{symbol}/close`

Immediately closes an open position at the current market price.

- **Path Parameter**:
  - `symbol` (`str`): e.g. `AAPL`, `BTC%2FUSDT`, or `BTC-USDT`.
- **Request Body** (`ClosePositionRequest`, optional):
```json
{
  "market": "crypto",
  "reason": "Manual position close"
}
```
- **Response `200 OK`** (`ClosePositionResponse`):
```json
{
  "symbol": "BTC/USDT",
  "closed": true,
  "trade": {
    "id": "trd_01J...",
    "symbol": "BTC/USDT",
    "market": "crypto",
    "side": "sell",
    "quantity": 0.1,
    "price": 96451.75,
    "notional": 9645.175,
    "fee": 9.645,
    "slippage": 4.825,
    "realized_pnl": 135.53,
    "broker": "paper",
    "order_id": "ord_paper_01J...",
    "signal_id": null,
    "is_manual": true,
    "reasoning": "Manual position close",
    "executed_at": "2026-12-04T18:01:00Z"
  },
  "message": "Closed position BTC/USDT"
}
```
- **Error `404 Not Found`**: Position not found for symbol.

---

### 3.5 `GET /api/trades`

Returns historical executed trades ordered newest-first.

- **Query Parameters**:
  - `symbol` (`str`, optional)
  - `market` (`MarketType`, optional)
  - `limit` (`int`, optional, default `50`, min `1`, max `500`)
  - `offset` (`int`, optional, default `0`, min `0`)
- **Response `200 OK`** (`list[TradeRecord]`):
```json
[
  {
    "id": "trd_01J...",
    "symbol": "AAPL",
    "market": "us_stock",
    "side": "buy",
    "quantity": 25.0,
    "price": 240.12,
    "notional": 6003.0,
    "fee": 6.003,
    "slippage": 3.0,
    "realized_pnl": null,
    "broker": "paper",
    "order_id": "ord_paper_01J...",
    "signal_id": "sig_01J...",
    "is_manual": false,
    "reasoning": "Consensus BUY (0.78): Momentum + LLM bullish",
    "executed_at": "2026-12-04T16:30:00Z"
  }
]
```

---

### 3.6 `GET /api/profit/history`

Returns time-series equity and PnL curve ordered oldest-first.

- **Query Parameters**:
  - `limit` (`int`, optional, default `200`, min `1`, max `2000`)
- **Response `200 OK`** (`list[ProfitPoint]`):
```json
[
  {
    "timestamp": "2026-12-04T16:00:00Z",
    "equity": 100000.0,
    "cash": 100000.0,
    "positions_value": 0.0,
    "realized_pnl": 0.0,
    "unrealized_pnl": 0.0,
    "total_pnl": 0.0,
    "total_pnl_pct": 0.0,
    "drawdown_pct": 0.0
  }
]
```

---

### 3.7 `GET /api/signals`

Returns recent multi-agent consensus signals ordered newest-first.

- **Query Parameters**:
  - `symbol` (`str`, optional)
  - `market` (`MarketType`, optional)
  - `action` (`SignalAction`, optional)
  - `limit` (`int`, optional, default `50`, min `1`, max `500`)
- **Response `200 OK`** (`list[ConsensusSignal]`):
```json
[
  {
    "id": "sig_01J...",
    "symbol": "BTC/USDT",
    "market": "crypto",
    "action": "buy",
    "confidence": 0.76,
    "price_at_signal": 95000.0,
    "target_quantity": 0.1,
    "stop_loss": 92150.0,
    "take_profit": 100700.0,
    "votes": [
      {
        "agent_name": "momentum_agent",
        "action": "buy",
        "confidence": 0.82,
        "weight": 1.0,
        "reasoning": "EMA(12) crossed above EMA(26); RSI=58.4",
        "indicators": {"rsi": 58.4, "ema_fast": 94850.0, "ema_slow": 94120.0}
      },
      {
        "agent_name": "mean_reversion_agent",
        "action": "hold",
        "confidence": 0.50,
        "weight": 0.8,
        "reasoning": "Price near middle Bollinger Band",
        "indicators": {"z_score": 0.35}
      }
    ],
    "risk_approved": true,
    "risk_rejection_reason": null,
    "executed": true,
    "reasoning_summary": "Weighted consensus BUY with confidence 0.76; risk checks passed.",
    "created_at": "2026-12-04T17:00:00Z"
  }
]
```

---

### 3.8 `GET /api/market/quotes`

Returns latest market quotes for watchlist or requested symbols.

- **Query Parameters**:
  - `symbols` (`str`, optional): comma-separated list, e.g. `BTC/USDT,ETH/USDT,AAPL`. If omitted, returns quotes for all enabled watchlist items.
  - `market` (`MarketType`, optional)
- **Response `200 OK`** (`list[Quote]`):
```json
[
  {
    "symbol": "BTC/USDT",
    "market": "crypto",
    "price": 96500.0,
    "bid": 96495.0,
    "ask": 96505.0,
    "change_24h_pct": 2.45,
    "volume_24h": 18540.2,
    "timestamp": "2026-12-04T18:00:00Z",
    "source": "binance_public"
  }
]
```

---

### 3.9 `GET /api/market/candles`

Returns OHLCV candles ordered oldest-first for charting and analysis.

- **Query Parameters**:
  - `symbol` (`str`, **required**), e.g. `BTC/USDT` or `AAPL`
  - `market` (`MarketType`, **required**): `"crypto"` or `"us_stock"`
  - `timeframe` (`str`, optional, default `"15m"`): e.g. `"1m"`, `"5m"`, `"15m"`, `"1h"`, `"4h"`, `"1d"`
  - `limit` (`int`, optional, default `100`, min `10`, max `1000`)
- **Response `200 OK`** (`list[Candle]`):
```json
[
  {
    "symbol": "BTC/USDT",
    "market": "crypto",
    "timeframe": "15m",
    "timestamp": "2026-12-04T17:45:00Z",
    "open": 96200.0,
    "high": 96600.0,
    "low": 96100.0,
    "close": 96500.0,
    "volume": 312.4
  }
]
```

---

### 3.10 `POST /api/orders/manual`

Places an immediate manual market order through the active broker (subject to risk checks and kill switch).

- **Request Body** (`ManualOrderRequest` — at least one of `quantity` or `notional_usd` MUST be provided):
```json
{
  "symbol": "ETH/USDT",
  "market": "crypto",
  "side": "buy",
  "quantity": null,
  "notional_usd": 2500.0,
  "stop_loss_pct": 0.03,
  "take_profit_pct": 0.06,
  "reason": "Manual entry from Tab S8+"
}
```
- **Response `200 OK`** (`ManualOrderResponse`):
```json
{
  "accepted": true,
  "trade": {
    "id": "trd_01J...",
    "symbol": "ETH/USDT",
    "market": "crypto",
    "side": "buy",
    "quantity": 0.7139,
    "price": 3501.75,
    "notional": 2500.0,
    "fee": 2.5,
    "slippage": 1.25,
    "realized_pnl": null,
    "broker": "paper",
    "order_id": "ord_paper_01J...",
    "signal_id": null,
    "is_manual": true,
    "reasoning": "Manual entry from Tab S8+",
    "executed_at": "2026-12-04T18:02:00Z"
  },
  "position": {
    "symbol": "ETH/USDT",
    "market": "crypto",
    "side": "buy",
    "quantity": 0.7139,
    "avg_entry_price": 3501.75,
    "current_price": 3500.0,
    "market_value": 2498.65,
    "cost_basis": 2502.5,
    "unrealized_pnl": -3.85,
    "unrealized_pnl_pct": -0.1538,
    "stop_loss": 3396.7,
    "take_profit": 3711.86,
    "broker": "paper",
    "opened_at": "2026-12-04T18:02:00Z",
    "updated_at": "2026-12-04T18:02:00Z"
  },
  "message": "Manual BUY order filled for ETH/USDT"
}
```
- **Error `400 Bad Request` / `409 Conflict`**: Validation error, insufficient funds, or kill switch active.

---

### 3.11 `POST /api/bot/start`

Starts the autonomous background trading loop. Refuses to start if `kill_switch_active == true` (`409 Conflict`).

- **Response `200 OK`** (`BotStatusResponse`):
```json
{
  "running": true,
  "kill_switch_active": false,
  "broker": "paper",
  "tick_count": 0,
  "last_tick_at": null,
  "message": "Trading bot started",
  "timestamp": "2026-12-04T18:03:00Z"
}
```

---

### 3.12 `POST /api/bot/stop`

Gracefully stops the autonomous trading loop (keeps existing open positions untouched).

- **Response `200 OK`** (`BotStatusResponse`):
```json
{
  "running": false,
  "kill_switch_active": false,
  "broker": "paper",
  "tick_count": 12,
  "last_tick_at": "2026-12-04T18:15:00Z",
  "message": "Trading bot stopped",
  "timestamp": "2026-12-04T18:15:10Z"
}
```

---

### 3.13 `POST /api/bot/tick`

Executes one deterministic market-fetch + multi-agent evaluation + risk + order-execution cycle on demand.

- **Response `200 OK`** (`TickResponse`):
```json
{
  "tick_at": "2026-12-04T18:16:00Z",
  "quotes_updated": 5,
  "signals_generated": 5,
  "trades_executed": 1,
  "signals": [],
  "trades": [],
  "message": "Tick completed: 5 quotes, 5 signals, 1 trade"
}
```

---

### 3.14 `POST /api/bot/kill-switch`

Emergency circuit breaker. When `activate: true`, immediately stops the bot, blocks all new orders, and optionally liquidates all open positions. When `activate: false`, clears the kill switch flag (bot remains stopped until `POST /api/bot/start`).

- **Request Body** (`KillSwitchRequest`, optional — defaults to `activate=true, close_all_positions=true`):
```json
{
  "activate": true,
  "close_all_positions": true,
  "reason": "Emergency kill switch triggered"
}
```
- **Response `200 OK`** (`KillSwitchResponse`):
```json
{
  "running": false,
  "kill_switch_active": true,
  "broker": "paper",
  "tick_count": 12,
  "last_tick_at": "2026-12-04T18:15:00Z",
  "message": "Kill switch activated; closed 2 open positions",
  "timestamp": "2026-12-04T18:17:00Z",
  "closed_symbols": ["BTC/USDT", "AAPL"]
}
```

---

### 3.15 `POST /api/bot/reset-paper`

Resets the simulated paper trading portfolio (clears paper positions, trades, signals, and equity history, and resets cash balance to `initial_capital`). Refused if bot is currently running (`409 Conflict`).

- **Request Body** (`ResetPaperRequest`, optional):
```json
{
  "initial_capital": 100000.0
}
```
- **Response `200 OK`** (`ResetPaperResponse`):
```json
{
  "reset": true,
  "initial_capital": 100000.0,
  "cash_balance": 100000.0,
  "message": "Paper trading portfolio reset",
  "timestamp": "2026-12-04T18:18:00Z"
}
```

---

### 3.16 `GET /api/config`

Returns the active `BotConfig`.

- **Response `200 OK`** (`BotConfig`):
```json
{
  "broker": "paper",
  "live_trading_enabled": false,
  "tick_interval_seconds": 60,
  "use_llm_agent": false,
  "llm_model": null,
  "paper_initial_capital": 100000.0,
  "watchlist": [
    {
      "symbol": "BTC/USDT",
      "market": "crypto",
      "enabled": true,
      "timeframe": "15m",
      "max_allocation_pct": null
    },
    {
      "symbol": "AAPL",
      "market": "us_stock",
      "enabled": true,
      "timeframe": "15m",
      "max_allocation_pct": null
    }
  ],
  "risk": {
    "max_position_pct": 0.15,
    "max_total_exposure_pct": 0.80,
    "max_daily_loss_pct": 0.05,
    "max_drawdown_pct": 0.15,
    "max_open_positions": 8,
    "stop_loss_pct": 0.03,
    "take_profit_pct": 0.06,
    "min_signal_confidence": 0.60,
    "cooldown_seconds": 300
  }
}
```

---

### 3.17 `PUT /api/config`

Validates, persists, and applies a new `BotConfig`.

- **Safety Rule**: Switching `broker` to any live mode (`toro_live`, `b3_mt5_live`, `mercadobitcoin_live`, `foxbit_live`, `binance_live`, `okx_live`, `bybit_live`, `kraken_live`) requires `live_trading_enabled == true` in **both** the request payload and server environment (`LIVE_TRADING_ENABLED=true`), otherwise returns `403 Forbidden`.
- **Request Body**: `BotConfig`
- **Response `200 OK`**: updated `BotConfig`

---

### 3.19 `GET /api/brokers`

Lists all 8 supported exchange broker providers in Brazil-first order (`toro`, `b3_mt5`, `mercadobitcoin`, `foxbit`, `binance`, `okx`, `bybit`, `kraken`), their modes, supported markets, and masked credential status (never returning `api_secret` or `passphrase`).

- **Response `200 OK`** (`list[BrokerInfo]`):
```json
[
  {
    "provider": "toro",
    "display_name": "Toro Investimentos (MT5)",
    "modes": ["toro_demo", "toro_live"],
    "supported_markets": ["b3_stock"],
    "configured_testnet": true,
    "configured_live": false,
    "masked_api_key_testnet": "tr12****xy89",
    "masked_api_key_live": null,
    "base_url_testnet": "https://mt5.example.com",
    "base_url_live": null,
    "requires_passphrase": false,
    "notes": "Corretagem zero na B3 via MetaTrader 5 Bridge..."
  }
]
```

---

### 3.20 `PUT /api/brokers/{provider}/credentials`

Encrypts `api_key`, `api_secret`, and optional `passphrase` using AES-256-GCM (PBKDF2-HMAC-SHA256, 200,000 iterations) into SQLite and reloads the active `TradingEngine` broker if applicable.

- **Path Parameter**: `provider` (`toro` | `b3_mt5` | `mercadobitcoin` | `foxbit` | `binance` | `okx` | `bybit` | `kraken`)
- **Request Body** (`BrokerCredentialsInput`):
```json
{
  "api_key": "your-api-key",
  "api_secret": "your-api-secret",
  "passphrase": null,
  "is_testnet": true,
  "base_url": null
}
```
- **Response `200 OK`**: updated `BrokerInfo` (masked key only; never returns secrets)

---

### 3.21 `DELETE /api/brokers/{provider}/credentials`

Removes stored encrypted credentials for a provider/environment and reloads the active broker.

- **Query Parameter**: `is_testnet` (`bool`, default `true`)
- **Response `200 OK`**: updated `BrokerInfo`

---

### 3.22 `POST /api/brokers/{provider}/test`

Tests public endpoint reachability, authentication, balance summary, and HTTP 451 / 403 geo-restrictions for a specific `BrokerMode`.

- **Request Body** (`BrokerTestRequest`):
```json
{
  "mode": "okx_demo"
}
```
- **Response `200 OK`** (`BrokerTestResponse`):
```json
{
  "provider": "okx",
  "mode": "okx_demo",
  "reachable": true,
  "authenticated": false,
  "latency_ms": 142.5,
  "balance_summary": {},
  "geo_restricted": false,
  "message": "OKX acessível, mas credenciais (Key/Secret/Passphrase) não configuradas."
}
```

---

### 3.18 `POST /api/backtest`

Runs a deterministic historical simulation using the multi-agent engine and risk rules over historical OHLCV candles.

- **Request Body** (`BacktestRequest`):
```json
{
  "symbol": "BTC/USDT",
  "market": "crypto",
  "timeframe": "1h",
  "lookback_days": 90,
  "initial_capital": 100000.0,
  "fee_rate": 0.001,
  "slippage_rate": 0.0005,
  "risk": null
}
```
- **Response `200 OK`** (`BacktestResult`):
```json
{
  "symbol": "BTC/USDT",
  "market": "crypto",
  "timeframe": "1h",
  "start_at": "2026-09-05T18:00:00Z",
  "end_at": "2026-12-04T18:00:00Z",
  "initial_capital": 100000.0,
  "final_equity": 108420.5,
  "total_return_pct": 8.4205,
  "max_drawdown_pct": 3.15,
  "sharpe_ratio": 1.62,
  "win_rate": 0.625,
  "total_trades": 16,
  "profit_factor": 1.94,
  "equity_curve": [],
  "trades": []
}
```

---

## 4. WebSocket Stream: `WS /ws/live`

Streams real-time `BotEvent` JSON frames from backend to connected clients (such as the Flutter tablet app).

- **URL**: `ws://<host>:8000/ws/live` (or `ws://<host>:8000/ws/live?token=<APP_API_TOKEN>` when auth is enabled).
- **Frame Format** (`BotEvent`):
```json
{
  "event_type": "tick_completed",
  "timestamp": "2026-12-04T18:20:00Z",
  "message": "Tick #13 completed",
  "data": {
    "total_equity": 100450.25,
    "unrealized_pnl": 329.75,
    "trades_executed": 0
  }
}
```

### Standard `event_type` Values

| `event_type` | Description | Typical `data` fields |
|---|---|---|
| `"connected"` | Sent immediately upon WebSocket handshake | `bot_running`, `kill_switch_active`, `broker` |
| `"heartbeat"` | Periodic keepalive every ~25s | `bot_running`, `timestamp` |
| `"bot_status"` | Bot started, stopped, or config updated | `running`, `kill_switch_active`, `broker` |
| `"quote_update"` | Updated market price snapshot | `quotes` (`list[Quote]`) |
| `"signal_generated"` | New `ConsensusSignal` evaluated | `signal` (`ConsensusSignal`) |
| `"trade_executed"` | Order filled | `trade` (`TradeRecord`), `position` (`Position \| null`) |
| `"position_updated"` | Open position PnL or close update | `position` (`Position`) or `closed_symbol` |
| `"tick_completed"` | End of a full bot cycle | `tick_count`, `total_equity`, `trades_executed` |
| `"kill_switch"` | Emergency kill switch activated/cleared | `activate`, `closed_symbols` |
| `"error"` | Non-fatal runtime warning/error | `source`, `detail` |

- **Client-to-Server Messages**: Optional JSON `{"type": "ping"}` receives a `"heartbeat"` `BotEvent`.
