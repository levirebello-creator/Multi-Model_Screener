"""
universe.py — Builds the master list of actively listed Indian equities.

Dedupe strategy: NSE's official equity list and BSE's scrip master both
carry an ISIN (the only exchange-agnostic identifier for "same company").
We match on ISIN: if a company has both an NSE and a BSE listing, the BSE
listing is kept (per requirement); if it has only one, that one is kept.
Symbol-string matching (e.g. "RELIANCE" == "RELIANCE") is NOT used as the
primary key, since BSE listings are commonly identified by numeric scrip
codes rather than NSE-style symbols, and the same symbol text can't be
trusted to mean the same company across exchanges.

LIVE-SOURCE FRAGILITY: both nseindia.com and bseindia.com employ anti-bot
protections that frequently 403 scripted/server-side requests (confirmed
in testing). When a live fetch fails, this module falls back to whatever
was last successfully persisted in the database (so a single successful
fetch is durable across restarts). Only if the database has never been
populated at all does it fall back to a small bootstrap seed list, purely
so the app has something to operate on for its very first run.
"""

from datetime import datetime
from io import StringIO

import pandas as pd
import requests

import database as db

NSE_EQUITY_LIST_URL = "https://nsearchives.nseindia.com/content/equity/EQUITY_L.csv"
BSE_SCRIP_LIST_URL = (
    "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
    "?Group=&Scrip=&industry=&segment=Equity&status=Active"
)

_NSE_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "text/csv,application/octet-stream"}
_BSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
    "Referer": "https://www.bseindia.com/",
}

# Bootstrap-only seed (large/mid-cap, dual-listed names) — used solely to
# give the app a usable universe on a brand-new install before any live
# fetch has ever succeeded. Once a live fetch succeeds even once, this is
# never consulted again (the DB takes over).
_BOOTSTRAP_SEED = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "HINDUNILVR", "ITC",
    "SBIN", "BHARTIARTL", "BAJFINANCE", "LT", "KOTAKBANK", "AXISBANK",
    "ASIANPAINT", "MARUTI", "SUNPHARMA", "TITAN", "ULTRACEMCO", "WIPRO",
    "ONGC", "NTPC", "POWERGRID", "TATAMOTORS", "TATASTEEL", "ADANIENT",
    "ADANIPORTS", "COALINDIA", "BAJAJFINSV", "HCLTECH", "NESTLEIND",
]


def _looks_like_equity_symbol(sym: str) -> bool:
    """Filters out obviously non-equity instruments (bonds/debt series often
    carry numeric-prefixed codes like '11DPR', '08AQD' on BSE's 'Equity'
    segment, which is inconsistently populated)."""
    if not sym or len(sym) < 2:
        return False
    return sym[0].isalpha()


def _fetch_nse_live():
    """Returns list[dict(symbol, name, isin)] or None on failure."""
    try:
        r = requests.get(NSE_EQUITY_LIST_URL, headers=_NSE_HEADERS, timeout=10)
        r.raise_for_status()
        df = pd.read_csv(StringIO(r.text))
        df.columns = [c.strip().upper() for c in df.columns]
        if "SYMBOL" not in df.columns:
            return None
        isin_col = next((c for c in df.columns if "ISIN" in c), None)
        name_col = next((c for c in df.columns if "NAME" in c), None)

        out = []
        for _, row in df.iterrows():
            sym = str(row.get("SYMBOL", "")).strip().upper()
            if not _looks_like_equity_symbol(sym):
                continue
            out.append({
                "symbol": sym,
                "name": str(row.get(name_col, "")).strip() if name_col else sym,
                "isin": str(row.get(isin_col, "")).strip().upper() if isin_col else None,
            })
        return out if len(out) > 50 else None
    except Exception:
        return None


def _fetch_bse_live():
    """Returns list[dict(symbol/scrip_code, name, isin)] or None on failure.
    Field names on this unofficial endpoint aren't formally documented and
    have shifted historically, so candidate keys are tried defensively."""
    try:
        r = requests.get(BSE_SCRIP_LIST_URL, headers=_BSE_HEADERS, timeout=10)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list) or len(data) < 50:
            return None

        out = []
        for row in data:
            scrip_code = (
                row.get("scrip_cd") or row.get("Scrip_Cd") or row.get("SCRIP_CD")
                or row.get("scrip_code") or row.get("SecurityCode")
            )
            symbol = (
                row.get("scrip_id") or row.get("Scrip_Id") or row.get("SCRIP_ID")
                or row.get("symbol") or row.get("Symbol")
            )
            name = (
                row.get("scrip_name") or row.get("Scrip_Name") or row.get("SCRIP_NAME")
                or row.get("CompanyName") or symbol
            )
            isin = row.get("isin") or row.get("ISIN") or row.get("ISIN_Code")

            ticker_id = str(scrip_code).strip() if scrip_code else (str(symbol).strip() if symbol else None)
            if not ticker_id or not isin:
                continue  # without ISIN we can't safely dedupe against NSE, so skip
            out.append({
                "scrip_code": str(scrip_code).strip() if scrip_code else None,
                "symbol": str(symbol).strip().upper() if symbol else str(scrip_code).strip(),
                "name": str(name).strip(),
                "isin": str(isin).strip().upper(),
            })
        return out if len(out) > 50 else None
    except Exception:
        return None


def _merge_prefer_bse(nse_rows, bse_rows):
    """ISIN-keyed merge: BSE listing wins on overlap; otherwise keep whichever
    exchange has the listing. Returns list of company dicts ready for DB upsert."""
    bse_by_isin = {r["isin"]: r for r in bse_rows if r.get("isin")}
    nse_by_isin = {r["isin"]: r for r in nse_rows if r.get("isin")}

    now_str = datetime.utcnow().isoformat()
    merged = {}

    for isin, r in bse_by_isin.items():
        ticker_symbol = r.get("scrip_code") or r["symbol"]
        yf_ticker = f"{ticker_symbol}.BO"
        merged[isin] = {
            "yf_ticker": yf_ticker, "symbol": r["symbol"], "name": r["name"],
            "exchange": "BSE", "isin": isin, "last_seen_at": now_str,
        }

    for isin, r in nse_by_isin.items():
        if isin in merged:
            continue  # BSE listing already wins for this company
        yf_ticker = f"{r['symbol']}.NS"
        merged[isin] = {
            "yf_ticker": yf_ticker, "symbol": r["symbol"], "name": r["name"],
            "exchange": "NSE", "isin": isin, "last_seen_at": now_str,
        }

    # NSE rows without a usable ISIN still get included (can't be deduped
    # against BSE, but excluding them would silently shrink the universe)
    for r in nse_rows:
        if not r.get("isin") and _looks_like_equity_symbol(r["symbol"]):
            yf_ticker = f"{r['symbol']}.NS"
            merged.setdefault(f"NOISIN-{yf_ticker}", {
                "yf_ticker": yf_ticker, "symbol": r["symbol"], "name": r["name"],
                "exchange": "NSE", "isin": None, "last_seen_at": now_str,
            })

    return list(merged.values())


def refresh_universe_from_live() -> tuple:
    """
    Attempts a live NSE + BSE fetch, merges with BSE-preferred dedup, and
    persists into the database (marking anything no longer present as
    inactive — handles delistings automatically).
    Returns (success: bool, label: str, count: int).
    """
    nse_rows = _fetch_nse_live()
    bse_rows = _fetch_bse_live()

    if not nse_rows and not bse_rows:
        return False, "Both NSE and BSE live sources unreachable", 0

    merged = _merge_prefer_bse(nse_rows or [], bse_rows or [])
    if not merged:
        return False, "Live sources returned no usable equity rows", 0

    db.upsert_companies(merged)
    db.mark_inactive_companies_not_in([m["yf_ticker"] for m in merged], datetime.utcnow().isoformat())
    db.set_meta("last_universe_refresh", datetime.utcnow().isoformat())

    parts = []
    parts.append(f"{len(nse_rows)} NSE" if nse_rows else "NSE unavailable")
    parts.append(f"{len(bse_rows)} BSE" if bse_rows else "BSE unavailable")
    bse_pref_count = sum(1 for m in merged if m["exchange"] == "BSE")
    label = (
        f"Live refresh — {' + '.join(parts)} raw rows merged into "
        f"{len(merged)} unique companies ({bse_pref_count} via BSE preference)"
    )
    return True, label, len(merged)


def get_master_universe(force_live_refresh: bool = False) -> tuple:
    """
    Returns (list_of_company_dicts, label). Source priority:
      1. Live refresh (only if force_live_refresh=True, or DB is empty)
      2. Existing DB contents (persisted from a prior successful live refresh)
      3. Bootstrap seed (only if DB has genuinely never been populated)
    """
    existing_count = db.company_count()

    if force_live_refresh or existing_count == 0:
        ok, label, count = refresh_universe_from_live()
        if ok:
            return db.get_active_companies(), label
        if existing_count > 0:
            last_refresh = db.get_meta("last_universe_refresh", "unknown time")
            return (
                db.get_active_companies(),
                f"Live refresh failed ({label}) — using database universe from last "
                f"successful refresh ({last_refresh})",
            )
        # DB has never been populated and live fetch just failed: bootstrap
        now_str = datetime.utcnow().isoformat()
        seed_rows = [
            {"yf_ticker": f"{s}.NS", "symbol": s, "name": s, "exchange": "NSE",
             "isin": None, "last_seen_at": now_str}
            for s in _BOOTSTRAP_SEED
        ]
        db.upsert_companies(seed_rows)
        return db.get_active_companies(), (
            f"Bootstrap seed — live NSE/BSE fetch failed on first run ({label}); "
            f"using a small curated seed list until the next successful live refresh"
        )

    return db.get_active_companies(), (
        f"Database universe ({existing_count} companies, last refreshed "
        f"{db.get_meta('last_universe_refresh', 'unknown time')})"
    )
