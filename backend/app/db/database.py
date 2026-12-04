"""Thread-safe SQLite database layer in WAL mode for AI Trader Bot."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import unquote

from app.core.config import get_settings
from app.models import (
    AgentVote,
    BotConfig,
    BotEvent,
    BrokerMode,
    ConsensusSignal,
    MarketType,
    OrderSide,
    Position,
    ProfitPoint,
    SignalAction,
    TradeRecord,
    utc_now,
)

_UNSET = object()
_CRYPTO_QUOTES = ("USDT", "USDC", "BUSD", "FDUSD", "USD", "BTC", "ETH", "EUR")


def _to_iso(dt: datetime) -> str:
    """Serialize a datetime to ISO-8601 UTC string."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_dt(value: str | datetime) -> datetime:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _enum_val(value: Any) -> str:
    return value.value if hasattr(value, "value") else str(value)


def normalize_symbol(symbol: str, market: MarketType | str | None = None) -> str:
    """Normalize instrument symbols across URL-encoded, dash, and slash notations.

    Examples:
        "BTC-USDT" -> "BTC/USDT"
        "btc%2Fusdt" -> "BTC/USDT"
        "aapl" -> "AAPL"
    """
    cleaned = unquote(symbol).strip().upper()
    if "/" in cleaned:
        base, quote = cleaned.split("/", 1)
        return f"{base.strip()}/{quote.strip()}"

    market_val = _enum_val(market).lower() if market is not None else None
    if "-" in cleaned:
        parts = cleaned.split("-", 1)
        if market_val == MarketType.CRYPTO.value or (
            market_val is None and parts[1] in _CRYPTO_QUOTES
        ):
            return f"{parts[0].strip()}/{parts[1].strip()}"

    if market_val == MarketType.CRYPTO.value:
        for quote in _CRYPTO_QUOTES:
            if cleaned.endswith(quote) and len(cleaned) > len(quote):
                return f"{cleaned[:-len(quote)]}/{quote}"

    if market_val == MarketType.B3_STOCK.value and cleaned.endswith(".SA"):
        return cleaned[:-3]

    return cleaned


class Database:
    """Thread-safe SQLite repository supporting WAL mode and domain model mapping."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        initial_capital: Optional[float] = None,
    ) -> None:
        settings = get_settings()
        self.db_path = db_path or settings.database_path
        self._default_initial_capital = (
            float(initial_capital)
            if initial_capital is not None
            else float(settings.paper_initial_capital)
        )
        self._lock = threading.RLock()

        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(
            self.db_path,
            check_same_thread=False,
            isolation_level=None,
        )
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.execute("PRAGMA busy_timeout=5000;")

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    def ping(self) -> bool:
        """Check whether SQLite responds to a trivial query."""
        try:
            with self._lock:
                row = self._conn.execute("SELECT 1").fetchone()
                return row is not None and row[0] == 1
        except sqlite3.Error:
            return False

    def init_schema(self) -> None:
        """Create all required tables and indexes if they do not exist."""
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    broker TEXT PRIMARY KEY,
                    initial_capital REAL NOT NULL,
                    cash_balance REAL NOT NULL,
                    realized_pnl REAL NOT NULL DEFAULT 0.0,
                    peak_equity REAL NOT NULL,
                    max_drawdown_pct REAL NOT NULL DEFAULT 0.0,
                    daily_pnl REAL NOT NULL DEFAULT 0.0,
                    daily_anchor_equity REAL NOT NULL,
                    daily_anchor_date TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS positions (
                    symbol TEXT PRIMARY KEY,
                    market TEXT NOT NULL,
                    side TEXT NOT NULL DEFAULT 'buy',
                    quantity REAL NOT NULL,
                    avg_entry_price REAL NOT NULL,
                    current_price REAL NOT NULL,
                    market_value REAL NOT NULL,
                    cost_basis REAL NOT NULL,
                    unrealized_pnl REAL NOT NULL,
                    unrealized_pnl_pct REAL NOT NULL,
                    stop_loss REAL,
                    take_profit REAL,
                    trailing_stop_pct REAL,
                    high_water_mark REAL,
                    broker TEXT NOT NULL DEFAULT 'paper',
                    opened_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS trades (
                    id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    market TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    price REAL NOT NULL,
                    notional REAL NOT NULL,
                    fee REAL NOT NULL DEFAULT 0.0,
                    slippage REAL NOT NULL DEFAULT 0.0,
                    realized_pnl REAL,
                    broker TEXT NOT NULL DEFAULT 'paper',
                    order_id TEXT,
                    signal_id TEXT,
                    is_manual INTEGER NOT NULL DEFAULT 0,
                    reasoning TEXT NOT NULL DEFAULT '',
                    executed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_trades_executed_at ON trades (executed_at DESC);
                CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades (symbol);

                CREATE TABLE IF NOT EXISTS profit_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    equity REAL NOT NULL,
                    cash REAL NOT NULL,
                    positions_value REAL NOT NULL,
                    realized_pnl REAL NOT NULL,
                    unrealized_pnl REAL NOT NULL,
                    total_pnl REAL NOT NULL,
                    total_pnl_pct REAL NOT NULL,
                    drawdown_pct REAL NOT NULL DEFAULT 0.0
                );

                CREATE TABLE IF NOT EXISTS signals (
                    id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    market TEXT NOT NULL,
                    action TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    price_at_signal REAL NOT NULL,
                    target_quantity REAL,
                    stop_loss REAL,
                    take_profit REAL,
                    votes_json TEXT NOT NULL,
                    risk_approved INTEGER NOT NULL DEFAULT 1,
                    risk_rejection_reason TEXT,
                    executed INTEGER NOT NULL DEFAULT 0,
                    reasoning_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_signals_created_at ON signals (created_at DESC);

                CREATE TABLE IF NOT EXISTS bot_config (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bot_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '',
                    data_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS bot_state (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS broker_credentials (
                    provider TEXT NOT NULL,
                    is_testnet INTEGER NOT NULL,
                    encrypted_payload TEXT NOT NULL,
                    base_url TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (provider, is_testnet)
                );
                """
            )
            self._ensure_account_locked(BrokerMode.PAPER.value)

    def _ensure_account_locked(
        self,
        broker: str,
        initial_capital: Optional[float] = None,
    ) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM accounts WHERE broker = ?", (broker,)
        ).fetchone()
        if row is not None:
            return row

        cap = (
            float(initial_capital)
            if initial_capital is not None
            else self._default_initial_capital
        )
        now = utc_now()
        now_iso = _to_iso(now)
        today_str = now.date().isoformat()
        self._conn.execute(
            """
            INSERT INTO accounts (
                broker, initial_capital, cash_balance, realized_pnl,
                peak_equity, max_drawdown_pct, daily_pnl,
                daily_anchor_equity, daily_anchor_date, updated_at
            ) VALUES (?, ?, ?, 0.0, ?, 0.0, 0.0, ?, ?, ?)
            """,
            (broker, cap, cap, cap, cap, today_str, now_iso),
        )
        row = self._conn.execute(
            "SELECT * FROM accounts WHERE broker = ?", (broker,)
        ).fetchone()
        assert row is not None
        return row

    def get_account(self, broker: BrokerMode | str = BrokerMode.PAPER) -> dict[str, Any]:
        """Return the account row dict for the given broker, initializing if absent."""
        broker_key = _enum_val(broker)
        with self._lock:
            row = self._ensure_account_locked(broker_key)
            return dict(row)

    def update_account(
        self,
        updates: Optional[dict[str, Any]] = None,
        *,
        broker: BrokerMode | str = BrokerMode.PAPER,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Update fields on an account row and return the updated account dict."""
        merged: dict[str, Any] = {}
        if isinstance(updates, (str, BrokerMode)):
            broker = updates
        elif updates is not None:
            merged.update(updates)
        merged.update(kwargs)

        broker_key = _enum_val(broker)
        allowed = {
            "initial_capital",
            "cash_balance",
            "realized_pnl",
            "peak_equity",
            "max_drawdown_pct",
            "daily_pnl",
            "daily_anchor_equity",
            "daily_anchor_date",
            "updated_at",
        }
        filtered = {k: v for k, v in merged.items() if k in allowed}
        filtered.setdefault("updated_at", _to_iso(utc_now()))
        if isinstance(filtered["updated_at"], datetime):
            filtered["updated_at"] = _to_iso(filtered["updated_at"])

        with self._lock:
            existing = dict(self._ensure_account_locked(broker_key))
            existing.update(filtered)
            self._conn.execute(
                """
                UPDATE accounts
                SET initial_capital = ?,
                    cash_balance = ?,
                    realized_pnl = ?,
                    peak_equity = ?,
                    max_drawdown_pct = ?,
                    daily_pnl = ?,
                    daily_anchor_equity = ?,
                    daily_anchor_date = ?,
                    updated_at = ?
                WHERE broker = ?
                """,
                (
                    existing["initial_capital"],
                    existing["cash_balance"],
                    existing["realized_pnl"],
                    existing["peak_equity"],
                    existing["max_drawdown_pct"],
                    existing["daily_pnl"],
                    existing["daily_anchor_equity"],
                    existing["daily_anchor_date"],
                    existing["updated_at"],
                    broker_key,
                ),
            )
            return dict(
                self._conn.execute(
                    "SELECT * FROM accounts WHERE broker = ?", (broker_key,)
                ).fetchone()
            )

    @staticmethod
    def _row_to_position(row: sqlite3.Row) -> Position:
        return Position(
            symbol=row["symbol"],
            market=MarketType(row["market"]),
            side=OrderSide(row["side"]),
            quantity=row["quantity"],
            avg_entry_price=row["avg_entry_price"],
            current_price=row["current_price"],
            market_value=row["market_value"],
            cost_basis=row["cost_basis"],
            unrealized_pnl=row["unrealized_pnl"],
            unrealized_pnl_pct=row["unrealized_pnl_pct"],
            stop_loss=row["stop_loss"],
            take_profit=row["take_profit"],
            broker=BrokerMode(row["broker"]),
            opened_at=_parse_dt(row["opened_at"]),
            updated_at=_parse_dt(row["updated_at"]),
        )

    def upsert_position(
        self,
        position: Position,
        trailing_stop_pct: Any = _UNSET,
        high_water_mark: Any = _UNSET,
    ) -> Position:
        """Insert or update an open position and optional trailing-stop metadata."""
        norm_symbol = normalize_symbol(position.symbol, position.market)
        with self._lock:
            existing = self._conn.execute(
                "SELECT trailing_stop_pct, high_water_mark FROM positions WHERE symbol = ?",
                (norm_symbol,),
            ).fetchone()

            if trailing_stop_pct is _UNSET:
                resolved_trailing = existing["trailing_stop_pct"] if existing else None
            else:
                resolved_trailing = trailing_stop_pct

            if high_water_mark is _UNSET:
                resolved_hwm = (
                    existing["high_water_mark"]
                    if existing and existing["high_water_mark"] is not None
                    else max(position.avg_entry_price, position.current_price)
                )
            else:
                resolved_hwm = high_water_mark

            self._conn.execute(
                """
                INSERT INTO positions (
                    symbol, market, side, quantity, avg_entry_price, current_price,
                    market_value, cost_basis, unrealized_pnl, unrealized_pnl_pct,
                    stop_loss, take_profit, trailing_stop_pct, high_water_mark,
                    broker, opened_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    market = excluded.market,
                    side = excluded.side,
                    quantity = excluded.quantity,
                    avg_entry_price = excluded.avg_entry_price,
                    current_price = excluded.current_price,
                    market_value = excluded.market_value,
                    cost_basis = excluded.cost_basis,
                    unrealized_pnl = excluded.unrealized_pnl,
                    unrealized_pnl_pct = excluded.unrealized_pnl_pct,
                    stop_loss = excluded.stop_loss,
                    take_profit = excluded.take_profit,
                    trailing_stop_pct = excluded.trailing_stop_pct,
                    high_water_mark = excluded.high_water_mark,
                    broker = excluded.broker,
                    opened_at = excluded.opened_at,
                    updated_at = excluded.updated_at
                """,
                (
                    norm_symbol,
                    _enum_val(position.market),
                    _enum_val(position.side),
                    float(position.quantity),
                    float(position.avg_entry_price),
                    float(position.current_price),
                    float(position.market_value),
                    float(position.cost_basis),
                    float(position.unrealized_pnl),
                    float(position.unrealized_pnl_pct),
                    position.stop_loss,
                    position.take_profit,
                    resolved_trailing,
                    resolved_hwm,
                    _enum_val(position.broker),
                    _to_iso(position.opened_at),
                    _to_iso(position.updated_at),
                ),
            )
            return position.model_copy(update={"symbol": norm_symbol})

    def get_position(
        self, symbol: str, market: MarketType | str | None = None
    ) -> Optional[Position]:
        """Fetch an open position by symbol (normalized), or None if absent."""
        norm = normalize_symbol(symbol, market)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM positions WHERE symbol = ?", (norm,)
            ).fetchone()
            return self._row_to_position(row) if row is not None else None

    def get_position_meta(
        self, symbol: str, market: MarketType | str | None = None
    ) -> Optional[dict[str, Any]]:
        """Fetch full position metadata including stop_loss, take_profit, trailing_stop_pct, and high_water_mark."""
        norm = normalize_symbol(symbol, market)
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM positions WHERE symbol = ?", (norm,)
            ).fetchone()
            return dict(row) if row is not None else None

    def delete_position(
        self, symbol: str, market: MarketType | str | None = None
    ) -> bool:
        """Delete an open position by symbol. Returns True if a row was removed."""
        norm = normalize_symbol(symbol, market)
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM positions WHERE symbol = ?", (norm,)
            )
            return cur.rowcount > 0

    def list_positions(
        self, market: MarketType | str | None = None
    ) -> list[Position]:
        """List all open positions, optionally filtered by market."""
        with self._lock:
            if market is not None:
                rows = self._conn.execute(
                    "SELECT * FROM positions WHERE market = ? ORDER BY opened_at ASC",
                    (_enum_val(market),),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM positions ORDER BY opened_at ASC"
                ).fetchall()
            return [self._row_to_position(r) for r in rows]

    def insert_trade(self, trade: TradeRecord) -> TradeRecord:
        """Persist an executed trade record."""
        norm_symbol = normalize_symbol(trade.symbol, trade.market)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO trades (
                    id, symbol, market, side, quantity, price, notional,
                    fee, slippage, realized_pnl, broker, order_id, signal_id,
                    is_manual, reasoning, executed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trade.id,
                    norm_symbol,
                    _enum_val(trade.market),
                    _enum_val(trade.side),
                    float(trade.quantity),
                    float(trade.price),
                    float(trade.notional),
                    float(trade.fee),
                    float(trade.slippage),
                    trade.realized_pnl,
                    _enum_val(trade.broker),
                    trade.order_id,
                    trade.signal_id,
                    1 if trade.is_manual else 0,
                    trade.reasoning,
                    _to_iso(trade.executed_at),
                ),
            )
            return trade.model_copy(update={"symbol": norm_symbol})

    def list_trades(
        self,
        symbol: Optional[str] = None,
        market: MarketType | str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[TradeRecord]:
        """List historical trades ordered newest-first."""
        norm_symbol = normalize_symbol(symbol, market) if symbol is not None else None
        market_val = _enum_val(market) if market is not None else None

        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM trades
                WHERE (? IS NULL OR symbol = ?)
                  AND (? IS NULL OR market = ?)
                ORDER BY executed_at DESC, rowid DESC
                LIMIT ? OFFSET ?
                """,
                (
                    norm_symbol,
                    norm_symbol,
                    market_val,
                    market_val,
                    int(limit),
                    int(offset),
                ),
            ).fetchall()
            return [
                TradeRecord(
                    id=r["id"],
                    symbol=r["symbol"],
                    market=MarketType(r["market"]),
                    side=OrderSide(r["side"]),
                    quantity=r["quantity"],
                    price=r["price"],
                    notional=r["notional"],
                    fee=r["fee"],
                    slippage=r["slippage"],
                    realized_pnl=r["realized_pnl"],
                    broker=BrokerMode(r["broker"]),
                    order_id=r["order_id"],
                    signal_id=r["signal_id"],
                    is_manual=bool(r["is_manual"]),
                    reasoning=r["reasoning"],
                    executed_at=_parse_dt(r["executed_at"]),
                )
                for r in rows
            ]

    def insert_profit_snapshot(self, point: ProfitPoint) -> ProfitPoint:
        """Append an equity and PnL time-series snapshot."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO profit_history (
                    timestamp, equity, cash, positions_value,
                    realized_pnl, unrealized_pnl, total_pnl,
                    total_pnl_pct, drawdown_pct
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _to_iso(point.timestamp),
                    float(point.equity),
                    float(point.cash),
                    float(point.positions_value),
                    float(point.realized_pnl),
                    float(point.unrealized_pnl),
                    float(point.total_pnl),
                    float(point.total_pnl_pct),
                    float(point.drawdown_pct),
                ),
            )
            return point

    def list_profit_history(self, limit: int = 200) -> list[ProfitPoint]:
        """Return up to `limit` latest equity snapshots ordered oldest-first."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM profit_history ORDER BY id DESC LIMIT ?
                ) sub
                ORDER BY id ASC
                """,
                (int(limit),),
            ).fetchall()
            return [
                ProfitPoint(
                    timestamp=_parse_dt(r["timestamp"]),
                    equity=r["equity"],
                    cash=r["cash"],
                    positions_value=r["positions_value"],
                    realized_pnl=r["realized_pnl"],
                    unrealized_pnl=r["unrealized_pnl"],
                    total_pnl=r["total_pnl"],
                    total_pnl_pct=r["total_pnl_pct"],
                    drawdown_pct=r["drawdown_pct"],
                )
                for r in rows
            ]

    def insert_signal(self, signal: ConsensusSignal) -> ConsensusSignal:
        """Persist a multi-agent consensus signal."""
        norm_symbol = normalize_symbol(signal.symbol, signal.market)
        votes_json = json.dumps([v.model_dump(mode="json") for v in signal.votes])
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO signals (
                    id, symbol, market, action, confidence, price_at_signal,
                    target_quantity, stop_loss, take_profit, votes_json,
                    risk_approved, risk_rejection_reason, executed,
                    reasoning_summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    signal.id,
                    norm_symbol,
                    _enum_val(signal.market),
                    _enum_val(signal.action),
                    float(signal.confidence),
                    float(signal.price_at_signal),
                    signal.target_quantity,
                    signal.stop_loss,
                    signal.take_profit,
                    votes_json,
                    1 if signal.risk_approved else 0,
                    signal.risk_rejection_reason,
                    1 if signal.executed else 0,
                    signal.reasoning_summary,
                    _to_iso(signal.created_at),
                ),
            )
            return signal.model_copy(update={"symbol": norm_symbol})

    def list_signals(
        self,
        symbol: Optional[str] = None,
        market: MarketType | str | None = None,
        action: SignalAction | str | None = None,
        limit: int = 50,
    ) -> list[ConsensusSignal]:
        """List consensus signals ordered newest-first."""
        norm_symbol = normalize_symbol(symbol, market) if symbol is not None else None
        market_val = _enum_val(market) if market is not None else None
        action_val = _enum_val(action) if action is not None else None

        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM signals
                WHERE (? IS NULL OR symbol = ?)
                  AND (? IS NULL OR market = ?)
                  AND (? IS NULL OR action = ?)
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (
                    norm_symbol,
                    norm_symbol,
                    market_val,
                    market_val,
                    action_val,
                    action_val,
                    int(limit),
                ),
            ).fetchall()
            result: list[ConsensusSignal] = []
            for r in rows:
                votes_data = json.loads(r["votes_json"])
                votes = [AgentVote.model_validate(v) for v in votes_data]
                result.append(
                    ConsensusSignal(
                        id=r["id"],
                        symbol=r["symbol"],
                        market=MarketType(r["market"]),
                        action=SignalAction(r["action"]),
                        confidence=r["confidence"],
                        price_at_signal=r["price_at_signal"],
                        target_quantity=r["target_quantity"],
                        stop_loss=r["stop_loss"],
                        take_profit=r["take_profit"],
                        votes=votes,
                        risk_approved=bool(r["risk_approved"]),
                        risk_rejection_reason=r["risk_rejection_reason"],
                        executed=bool(r["executed"]),
                        reasoning_summary=r["reasoning_summary"],
                        created_at=_parse_dt(r["created_at"]),
                    )
                )
            return result

    def load_config(self, default_config: BotConfig) -> BotConfig:
        """Load persisted BotConfig, or store and return `default_config` if absent."""
        with self._lock:
            row = self._conn.execute(
                "SELECT config_json FROM bot_config WHERE id = 1"
            ).fetchone()
            if row is not None:
                return BotConfig.model_validate_json(row["config_json"])
            return self.save_config(default_config)

    def save_config(self, config: BotConfig) -> BotConfig:
        """Persist `BotConfig` as the active configuration."""
        now_iso = _to_iso(utc_now())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO bot_config (id, config_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (config.model_dump_json(), now_iso),
            )
            return config

    def insert_event(self, event: BotEvent) -> BotEvent:
        """Record a BotEvent in the audit/event log."""
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO bot_events (event_type, timestamp, message, data_json)
                VALUES (?, ?, ?, ?)
                """,
                (
                    event.event_type,
                    _to_iso(event.timestamp),
                    event.message,
                    json.dumps(event.data, default=str),
                ),
            )
            return event

    def get_bot_state(
        self,
        key: Optional[str] = None,
        default: Any = None,
    ) -> Any:
        """Get a single bot_state key, or all key-value pairs when key is None."""
        with self._lock:
            if key is not None:
                row = self._conn.execute(
                    "SELECT value_json FROM bot_state WHERE key = ?", (key,)
                ).fetchone()
                if row is None:
                    return default
                return json.loads(row["value_json"])

            rows = self._conn.execute("SELECT key, value_json FROM bot_state").fetchall()
            return {r["key"]: json.loads(r["value_json"]) for r in rows}

    def set_bot_state(
        self,
        key: Optional[str | dict[str, Any]] = None,
        value: Any = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Set one or more key/value pairs in bot_state."""
        items: dict[str, Any] = {}
        if isinstance(key, dict):
            items.update(key)
        elif key is not None:
            items[key] = value
        items.update(kwargs)

        now_iso = _to_iso(utc_now())
        with self._lock:
            for k, v in items.items():
                self._conn.execute(
                    """
                    INSERT INTO bot_state (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET
                        value_json = excluded.value_json,
                        updated_at = excluded.updated_at
                    """,
                    (k, json.dumps(v, default=str), now_iso),
                )
            return self.get_bot_state()

    def reset_paper_state(self, initial_capital: float) -> dict[str, Any]:
        """Reset paper trading positions, trades, signals, profit history, and account capital."""
        cap = float(initial_capital)
        if cap <= 0:
            raise ValueError("initial_capital must be positive")
        now = utc_now()
        now_iso = _to_iso(now)
        today_str = now.date().isoformat()
        paper_broker = BrokerMode.PAPER.value

        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                self._conn.execute(
                    "DELETE FROM positions WHERE broker = ?", (paper_broker,)
                )
                self._conn.execute(
                    "DELETE FROM trades WHERE broker = ?", (paper_broker,)
                )
                self._conn.execute("DELETE FROM signals")
                self._conn.execute("DELETE FROM profit_history")
                self._conn.execute(
                    """
                    INSERT INTO accounts (
                        broker, initial_capital, cash_balance, realized_pnl,
                        peak_equity, max_drawdown_pct, daily_pnl,
                        daily_anchor_equity, daily_anchor_date, updated_at
                    ) VALUES (?, ?, ?, 0.0, ?, 0.0, 0.0, ?, ?, ?)
                    ON CONFLICT(broker) DO UPDATE SET
                        initial_capital = excluded.initial_capital,
                        cash_balance = excluded.cash_balance,
                        realized_pnl = 0.0,
                        peak_equity = excluded.peak_equity,
                        max_drawdown_pct = 0.0,
                        daily_pnl = 0.0,
                        daily_anchor_equity = excluded.daily_anchor_equity,
                        daily_anchor_date = excluded.daily_anchor_date,
                        updated_at = excluded.updated_at
                    """,
                    (paper_broker, cap, cap, cap, cap, today_str, now_iso),
                )
                self._conn.execute("COMMIT;")
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

            return self.get_account(BrokerMode.PAPER)

    def upsert_broker_credentials(
        self,
        provider: str,
        is_testnet: bool,
        encrypted_payload: str,
        base_url: Optional[str] = None,
    ) -> dict[str, Any]:
        """Insert or update encrypted credentials for a broker provider/environment."""
        prov = provider.strip().lower()
        testnet_flag = 1 if is_testnet else 0
        now_iso = _to_iso(utc_now())
        clean_url = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO broker_credentials (
                    provider, is_testnet, encrypted_payload, base_url, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(provider, is_testnet) DO UPDATE SET
                    encrypted_payload = excluded.encrypted_payload,
                    base_url = excluded.base_url,
                    updated_at = excluded.updated_at
                """,
                (prov, testnet_flag, encrypted_payload, clean_url, now_iso),
            )
            return {
                "provider": prov,
                "is_testnet": bool(testnet_flag),
                "base_url": clean_url,
                "updated_at": now_iso,
            }

    def get_broker_credentials(
        self,
        provider: str,
        is_testnet: bool,
    ) -> Optional[dict[str, Any]]:
        """Fetch stored encrypted credentials row for a provider/environment, or None."""
        prov = provider.strip().lower()
        testnet_flag = 1 if is_testnet else 0
        with self._lock:
            row = self._conn.execute(
                """
                SELECT provider, is_testnet, encrypted_payload, base_url, updated_at
                FROM broker_credentials
                WHERE provider = ? AND is_testnet = ?
                """,
                (prov, testnet_flag),
            ).fetchone()
            if row is None:
                return None
            return {
                "provider": row["provider"],
                "is_testnet": bool(row["is_testnet"]),
                "encrypted_payload": row["encrypted_payload"],
                "base_url": row["base_url"],
                "updated_at": row["updated_at"],
            }

    def delete_broker_credentials(
        self,
        provider: str,
        is_testnet: bool,
    ) -> bool:
        """Delete stored credentials for a provider/environment. Returns True if removed."""
        prov = provider.strip().lower()
        testnet_flag = 1 if is_testnet else 0
        with self._lock:
            cur = self._conn.execute(
                """
                DELETE FROM broker_credentials
                WHERE provider = ? AND is_testnet = ?
                """,
                (prov, testnet_flag),
            )
            return cur.rowcount > 0

    def list_broker_credentials_meta(self) -> list[dict[str, Any]]:
        """List non-secret metadata for all stored broker credentials."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT provider, is_testnet, base_url, updated_at
                FROM broker_credentials
                ORDER BY provider ASC, is_testnet DESC
                """
            ).fetchall()
            return [
                {
                    "provider": r["provider"],
                    "is_testnet": bool(r["is_testnet"]),
                    "base_url": r["base_url"],
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
