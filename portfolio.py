"""
portfolio.py — Lightweight watchlist/portfolio functionality, backed by the
same persistent SQLite database as everything else (survives Streamlit
reruns and restarts).
"""

from datetime import datetime

import database as db


def add(yf_ticker: str, symbol: str, notes: str = "") -> None:
    db.add_to_portfolio(yf_ticker, symbol, notes, datetime.utcnow().isoformat())


def remove(yf_ticker: str) -> None:
    db.remove_from_portfolio(yf_ticker)


def list_items() -> list:
    return db.get_portfolio()


def is_in_portfolio(yf_ticker: str) -> bool:
    return any(p["yf_ticker"] == yf_ticker for p in db.get_portfolio())


def enrich_with_latest_scan(session_date: str) -> list:
    """Joins the watchlist with the latest scan results (if available) so
    the UI can show current score/signal/price alongside saved notes."""
    items = list_items()
    if not items:
        return []
    scan_rows = {r["yf_ticker"]: r for r in db.get_scan_results(session_date)}
    enriched = []
    for item in items:
        scan = scan_rows.get(item["yf_ticker"])
        enriched.append({
            **item,
            "price": scan["price"] if scan else None,
            "score": scan["score"] if scan else None,
            "label": scan["label"] if scan else "No scan data",
            "confidence": scan["confidence"] if scan else None,
        })
    return enriched
