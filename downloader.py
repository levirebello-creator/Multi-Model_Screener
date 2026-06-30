"""
downloader.py — Daily-only OHLCV fetching from yfinance, with retry,
incremental (append-only) updates, and DB persistence.

No intraday data is requested anywhere in this module. A ticker's full
history is only fully re-downloaded once (on first sighting); every
subsequent call fetches just the missing days since the last stored date.
"""

import time
from datetime import datetime, timedelta

import pandas as pd
import yfinance as yf

import database as db

MAX_RETRIES = 2
RETRY_BACKOFF_SECONDS = 1.5
FULL_HISTORY_PERIOD = "2y"


def _yf_history_with_retry(yf_ticker: str, period: str = None, start: str = None):
    last_exc = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            ticker_obj = yf.Ticker(yf_ticker)
            if start:
                df = ticker_obj.history(start=start, interval="1d", auto_adjust=True)
            else:
                df = ticker_obj.history(period=period, interval="1d", auto_adjust=True)
            if df is None or df.empty:
                return None
            df = df.dropna(subset=["Open", "High", "Low", "Close"])
            df.index = pd.to_datetime(df.index).tz_localize(None)
            return df
        except Exception as e:
            last_exc = e
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
    return None


def _df_to_ohlcv_rows(df: pd.DataFrame) -> list:
    rows = []
    for idx, row in df.iterrows():
        rows.append({
            "date": idx.strftime("%Y-%m-%d"),
            "open": float(row["Open"]), "high": float(row["High"]),
            "low": float(row["Low"]), "close": float(row["Close"]),
            "volume": float(row["Volume"]) if pd.notna(row["Volume"]) else 0.0,
        })
    return rows


def ensure_daily_history(yf_ticker: str, target_session_date: str) -> bool:
    """
    Ensures the DB has OHLCV data for `yf_ticker` up through (at least)
    `target_session_date`. Performs a full 2y download on first sighting,
    or an incremental fetch of only missing days otherwise.
    Returns True if usable data is now present, False otherwise.
    """
    last_date = db.get_last_ohlcv_date(yf_ticker)
    now_str = datetime.utcnow().isoformat()

    if last_date is None:
        df = _yf_history_with_retry(yf_ticker, period=FULL_HISTORY_PERIOD)
        if df is None or len(df) < 30:
            db.log_download(yf_ticker, now_str, "failed", "initial full-history fetch returned insufficient data")
            return False
        db.upsert_ohlcv(yf_ticker, _df_to_ohlcv_rows(df))
        db.log_download(yf_ticker, now_str, "ok", f"initial full history, {len(df)} rows")
        return db.get_last_ohlcv_date(yf_ticker) is not None

    if last_date >= target_session_date:
        return True  # already up to date, no network call needed

    start_dt = datetime.strptime(last_date, "%Y-%m-%d") + timedelta(days=1)
    df = _yf_history_with_retry(yf_ticker, start=start_dt.strftime("%Y-%m-%d"))
    if df is None or df.empty:
        # No new rows returned — could be a holiday gap, delisting, or a
        # transient failure. Either way the existing data remains usable.
        db.log_download(yf_ticker, now_str, "skipped", f"no new rows since {last_date}")
        return db.ohlcv_row_count(yf_ticker) >= 30

    db.upsert_ohlcv(yf_ticker, _df_to_ohlcv_rows(df))
    db.log_download(yf_ticker, now_str, "ok", f"incremental +{len(df)} rows since {last_date}")
    return True


def load_daily_dataframe(yf_ticker: str, limit_days: int = 400) -> pd.DataFrame:
    """Loads the stored OHLCV history for a ticker as a chronologically
    ordered, indicator-ready DataFrame (Open/High/Low/Close/Volume columns,
    DatetimeIndex)."""
    rows = db.get_ohlcv(yf_ticker, limit_days=limit_days)
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").rename(
        columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
    )
    return df.sort_index()
