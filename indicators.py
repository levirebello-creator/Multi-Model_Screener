"""
indicators.py — Daily-only technical indicator calculations.

All indicators operate purely on daily OHLCV candles (no intraday data is
used anywhere in this application). Computed manually with pandas/numpy
rather than via ta/pandas_ta, to keep the dependency surface small and
deployment-stable on Streamlit Community Cloud.
"""

import numpy as np
import pandas as pd


def calculate_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """df must have Open/High/Low/Close/Volume columns, daily frequency,
    chronologically ordered."""
    d = df.copy()
    d["SMA20"] = d["Close"].rolling(20).mean()
    d["SMA50"] = d["Close"].rolling(50).mean()
    d["SMA200"] = d["Close"].rolling(200).mean()
    d["EMA9"] = d["Close"].ewm(span=9, adjust=False).mean()
    d["EMA21"] = d["Close"].ewm(span=21, adjust=False).mean()

    delta = d["Close"].diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    d["RSI14"] = (100 - (100 / (1 + rs))).fillna(50)

    ema12 = d["Close"].ewm(span=12, adjust=False).mean()
    ema26 = d["Close"].ewm(span=26, adjust=False).mean()
    d["MACD"] = ema12 - ema26
    d["MACD_SIGNAL"] = d["MACD"].ewm(span=9, adjust=False).mean()
    d["MACD_HIST"] = d["MACD"] - d["MACD_SIGNAL"]

    high_low = d["High"] - d["Low"]
    high_close = (d["High"] - d["Close"].shift()).abs()
    low_close = (d["Low"] - d["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    d["ATR14"] = tr.ewm(alpha=1 / 14, adjust=False).mean()

    d["VOL_AVG20"] = d["Volume"].rolling(20).mean()
    d["VOL_RATIO"] = d["Volume"] / d["VOL_AVG20"].replace(0, np.nan)

    d["RES20"] = d["High"].rolling(20).max()
    d["SUP20"] = d["Low"].rolling(20).min()

    up_move = d["High"].diff()
    down_move = -d["Low"].diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr14 = tr.ewm(alpha=1 / 14, adjust=False).mean()
    plus_di = 100 * pd.Series(plus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / tr14.replace(0, np.nan)
    minus_di = 100 * pd.Series(minus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / tr14.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    d["ADX14"] = dx.ewm(alpha=1 / 14, adjust=False).mean()
    d["PLUS_DI"] = plus_di
    d["MINUS_DI"] = minus_di

    return d


INDICATOR_DB_COLUMNS = [
    "sma20", "sma50", "sma200", "ema9", "ema21", "rsi14",
    "macd", "macd_signal", "macd_hist", "atr14", "vol_avg20", "vol_ratio",
    "res20", "sup20", "adx14", "plus_di", "minus_di",
]

_COL_MAP = {
    "sma20": "SMA20", "sma50": "SMA50", "sma200": "SMA200",
    "ema9": "EMA9", "ema21": "EMA21", "rsi14": "RSI14",
    "macd": "MACD", "macd_signal": "MACD_SIGNAL", "macd_hist": "MACD_HIST",
    "atr14": "ATR14", "vol_avg20": "VOL_AVG20", "vol_ratio": "VOL_RATIO",
    "res20": "RES20", "sup20": "SUP20",
    "adx14": "ADX14", "plus_di": "PLUS_DI", "minus_di": "MINUS_DI",
}


def indicators_df_to_db_rows(ind_df: pd.DataFrame) -> list:
    """Converts the indicator DataFrame into row-dicts ready for DB upsert,
    using lowercase column names matching the `indicators` table schema."""
    rows = []
    for date_idx, row in ind_df.iterrows():
        date_str = date_idx.strftime("%Y-%m-%d") if hasattr(date_idx, "strftime") else str(date_idx)
        r = {"date": date_str}
        for db_col, df_col in _COL_MAP.items():
            val = row.get(df_col)
            r[db_col] = None if (val is None or (isinstance(val, float) and np.isnan(val))) else float(val)
        rows.append(r)
    return rows
