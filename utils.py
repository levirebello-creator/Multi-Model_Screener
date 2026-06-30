"""
utils.py — Shared helpers: IST timezone, EOD trading-session logic.

NOTE ON HOLIDAYS: this module determines the "last completed trading session"
using weekday + market-close-time rules only. It does NOT know NSE/BSE
holiday calendars (Diwali, Republic Day, etc.) since there's no maintenance-
free public API for this. On an exchange holiday, the app will think that
day's data should exist and simply find none available — the downloader
handles this by falling back to the most recent date that actually has
data in the source, so the app still works, but the holiday gap is closed a
day late from this module's perspective alone. This is documented as a
known limitation rather than silently pretending to be holiday-aware.
"""

from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)


def now_ist() -> datetime:
    return datetime.now(IST)


def is_trading_weekday(d: datetime) -> bool:
    return d.weekday() < 5  # Mon=0 ... Fri=4


def previous_weekday(d: datetime) -> datetime:
    prev = d - timedelta(days=1)
    while not is_trading_weekday(prev):
        prev -= timedelta(days=1)
    return prev


def get_last_completed_session_date(now: datetime = None) -> str:
    """
    Returns the date (YYYY-MM-DD) of the most recent trading session whose
    daily candle should be considered "complete" and usable, per the rule:
      - Before/at market close on a trading weekday -> use previous trading day
      - After market close on a trading weekday -> use that day
      - On a weekend -> use the most recent trading weekday before it
    Does not account for exchange holidays (see module docstring).
    """
    if now is None:
        now = now_ist()

    if not is_trading_weekday(now):
        session_day = previous_weekday(now)
        return session_day.strftime("%Y-%m-%d")

    if now.time() >= MARKET_CLOSE:
        return now.strftime("%Y-%m-%d")
    else:
        session_day = previous_weekday(now)
        return session_day.strftime("%Y-%m-%d")


def market_phase_label(now: datetime = None) -> str:
    """Human-readable phase indicator for the UI header."""
    if now is None:
        now = now_ist()
    if not is_trading_weekday(now):
        return "🔴 Market Closed (Weekend)"
    if now.time() < MARKET_OPEN:
        return "🟡 Pre-Market"
    if MARKET_OPEN <= now.time() < MARKET_CLOSE:
        return "🟢 Market Open (EOD-only mode — live ticks ignored)"
    return "🔴 Market Closed"
