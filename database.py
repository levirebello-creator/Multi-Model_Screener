"""
database.py — SQLite persistence layer.

Stores: company master, daily OHLCV, technical indicators, scan/ranking
results, and a lightweight watchlist/portfolio. Designed to persist across
Streamlit reruns and process restarts (file-backed, not in-memory).
"""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "indiapulse.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    yf_ticker TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    name TEXT,
    exchange TEXT NOT NULL,        -- 'NSE' or 'BSE'
    isin TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_seen_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_companies_active ON companies(is_active);
CREATE INDEX IF NOT EXISTS idx_companies_isin ON companies(isin);

CREATE TABLE IF NOT EXISTS ohlcv (
    yf_ticker TEXT NOT NULL,
    date TEXT NOT NULL,            -- YYYY-MM-DD
    open REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (yf_ticker, date)
);
CREATE INDEX IF NOT EXISTS idx_ohlcv_ticker_date ON ohlcv(yf_ticker, date);

CREATE TABLE IF NOT EXISTS indicators (
    yf_ticker TEXT NOT NULL,
    date TEXT NOT NULL,
    sma20 REAL, sma50 REAL, sma200 REAL,
    ema9 REAL, ema21 REAL,
    rsi14 REAL,
    macd REAL, macd_signal REAL, macd_hist REAL,
    atr14 REAL,
    vol_avg20 REAL, vol_ratio REAL,
    res20 REAL, sup20 REAL,
    adx14 REAL, plus_di REAL, minus_di REAL,
    PRIMARY KEY (yf_ticker, date)
);

CREATE TABLE IF NOT EXISTS scan_results (
    yf_ticker TEXT NOT NULL,
    scan_date TEXT NOT NULL,       -- the EOD session date this result reflects
    exchange TEXT,
    symbol TEXT,
    price REAL,
    change_pct REAL,
    score REAL,
    confidence REAL,
    label TEXT,
    reasons_json TEXT,
    trade_levels_json TEXT,
    enabled_models_json TEXT,
    PRIMARY KEY (yf_ticker, scan_date)
);
CREATE INDEX IF NOT EXISTS idx_scan_date ON scan_results(scan_date);

CREATE TABLE IF NOT EXISTS scan_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS portfolio (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    yf_ticker TEXT NOT NULL UNIQUE,
    symbol TEXT,
    added_at TEXT NOT NULL,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS download_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    yf_ticker TEXT,
    attempted_at TEXT,
    status TEXT,                   -- 'ok' | 'failed' | 'skipped'
    detail TEXT
);
"""


@contextmanager
def get_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)


# --------------------------------------------------------------------------
# scan_meta — small key/value store for tracking refresh state
# --------------------------------------------------------------------------

def set_meta(key: str, value: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO scan_meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def get_meta(key: str, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM scan_meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


# --------------------------------------------------------------------------
# companies
# --------------------------------------------------------------------------

def upsert_companies(rows: list):
    """rows: list of dicts with yf_ticker, symbol, name, exchange, isin, last_seen_at"""
    if not rows:
        return
    with get_conn() as conn:
        conn.executemany(
            """INSERT INTO companies (yf_ticker, symbol, name, exchange, isin, is_active, last_seen_at)
               VALUES (:yf_ticker, :symbol, :name, :exchange, :isin, 1, :last_seen_at)
               ON CONFLICT(yf_ticker) DO UPDATE SET
                 symbol=excluded.symbol, name=excluded.name, exchange=excluded.exchange,
                 isin=excluded.isin, is_active=1, last_seen_at=excluded.last_seen_at""",
            rows,
        )


def mark_inactive_companies_not_in(active_tickers: list, as_of: str):
    """Marks any company no longer present in the latest universe fetch as inactive
    (handles delistings without deleting historical data)."""
    if not active_tickers:
        return
    with get_conn() as conn:
        placeholders = ",".join("?" * len(active_tickers))
        conn.execute(
            f"UPDATE companies SET is_active=0 WHERE yf_ticker NOT IN ({placeholders}) AND is_active=1",
            active_tickers,
        )


def get_active_companies() -> list:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT yf_ticker, symbol, name, exchange FROM companies WHERE is_active=1"
        ).fetchall()
        return [dict(r) for r in rows]


def company_count() -> int:
    with get_conn() as conn:
        return conn.execute("SELECT COUNT(*) c FROM companies WHERE is_active=1").fetchone()["c"]


# --------------------------------------------------------------------------
# ohlcv
# --------------------------------------------------------------------------

def get_last_ohlcv_date(yf_ticker: str):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(date) d FROM ohlcv WHERE yf_ticker=?", (yf_ticker,)
        ).fetchone()
        return row["d"] if row and row["d"] else None


def upsert_ohlcv(yf_ticker: str, rows: list):
    """rows: list of dicts with date, open, high, low, close, volume"""
    if not rows:
        return
    with get_conn() as conn:
        conn.executemany(
            """INSERT INTO ohlcv (yf_ticker, date, open, high, low, close, volume)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(yf_ticker, date) DO UPDATE SET
                 open=excluded.open, high=excluded.high, low=excluded.low,
                 close=excluded.close, volume=excluded.volume""",
            [
                (yf_ticker, r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"])
                for r in rows
            ],
        )


def get_ohlcv(yf_ticker: str, limit_days: int = 400):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT date, open, high, low, close, volume FROM ohlcv "
            "WHERE yf_ticker=? ORDER BY date DESC LIMIT ?",
            (yf_ticker, limit_days),
        ).fetchall()
        return [dict(r) for r in rows][::-1]  # chronological order


def ohlcv_row_count(yf_ticker: str) -> int:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) c FROM ohlcv WHERE yf_ticker=?", (yf_ticker,)
        ).fetchone()
        return row["c"]


# --------------------------------------------------------------------------
# scan_results
# --------------------------------------------------------------------------

def upsert_scan_result(result: dict):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO scan_results
               (yf_ticker, scan_date, exchange, symbol, price, change_pct, score,
                confidence, label, reasons_json, trade_levels_json, enabled_models_json)
               VALUES (:yf_ticker, :scan_date, :exchange, :symbol, :price, :change_pct,
                       :score, :confidence, :label, :reasons_json, :trade_levels_json,
                       :enabled_models_json)
               ON CONFLICT(yf_ticker, scan_date) DO UPDATE SET
                 exchange=excluded.exchange, symbol=excluded.symbol, price=excluded.price,
                 change_pct=excluded.change_pct, score=excluded.score,
                 confidence=excluded.confidence, label=excluded.label,
                 reasons_json=excluded.reasons_json, trade_levels_json=excluded.trade_levels_json,
                 enabled_models_json=excluded.enabled_models_json""",
            result,
        )


def get_scan_results(scan_date: str) -> list:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM scan_results WHERE scan_date=?", (scan_date,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["reasons"] = json.loads(d.pop("reasons_json") or "[]")
            d["trade_levels"] = json.loads(d.pop("trade_levels_json") or "null")
            d["enabled_models"] = json.loads(d.pop("enabled_models_json") or "null")
            out.append(d)
        return out


def scan_exists_for_date(scan_date: str, enabled_models_key: str) -> bool:
    """Checks whether we already have results for this exact session date AND
    model-toggle combination (different toggle combos need separate scoring)."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) c FROM scan_results WHERE scan_date=? AND enabled_models_json=?",
            (scan_date, enabled_models_key),
        ).fetchone()
        return row["c"] > 0


def clear_scan_results(scan_date: str = None):
    with get_conn() as conn:
        if scan_date:
            conn.execute("DELETE FROM scan_results WHERE scan_date=?", (scan_date,))
        else:
            conn.execute("DELETE FROM scan_results")


# --------------------------------------------------------------------------
# portfolio / watchlist
# --------------------------------------------------------------------------

def add_to_portfolio(yf_ticker: str, symbol: str, notes: str, added_at: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio (yf_ticker, symbol, added_at, notes) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(yf_ticker) DO UPDATE SET notes=excluded.notes",
            (yf_ticker, symbol, added_at, notes),
        )


def remove_from_portfolio(yf_ticker: str):
    with get_conn() as conn:
        conn.execute("DELETE FROM portfolio WHERE yf_ticker=?", (yf_ticker,))


def get_portfolio() -> list:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM portfolio ORDER BY added_at DESC").fetchall()
        return [dict(r) for r in rows]


# --------------------------------------------------------------------------
# download log
# --------------------------------------------------------------------------

def log_download(yf_ticker: str, attempted_at: str, status: str, detail: str = ""):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO download_log (yf_ticker, attempted_at, status, detail) VALUES (?, ?, ?, ?)",
            (yf_ticker, attempted_at, status, detail),
        )
