"""
cache.py — EOD freshness orchestration.

This is the layer that implements the "don't redownload thousands of
stocks every rerun" requirement: on each Streamlit run, it checks whether
today's effective EOD session is already fully downloaded + scored in the
database. If so, everything loads instantly from SQLite with zero network
calls. If not (and the session has actually closed), it triggers exactly
the downloads needed to catch up — full history for new tickers,
incremental appends for existing ones — then persists the new scan.
"""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

import database as db
import downloader
import indicators
import ranking
import utils


def get_effective_session_date() -> str:
    return utils.get_last_completed_session_date()


def _enabled_models_cache_key(enabled_models: dict) -> str:
    return json.dumps(dict(sorted(enabled_models.items())))


def is_scan_fresh(session_date: str, enabled_models: dict) -> bool:
    return db.scan_exists_for_date(session_date, _enabled_models_cache_key(enabled_models))


def compute_trade_levels(daily_df, label: str, rr_target: float = 2.0):
    """ATR-based heuristic entry/stop-loss/target."""
    if daily_df is None or len(daily_df) < 20 or label == "HOLD":
        return None
    last = daily_df.iloc[-1]
    entry = float(last["Close"])
    atr = last["ATR14"]
    if pd.isna(atr) or atr <= 0:
        return None

    risk_per_share = 1.5 * float(atr)
    if label == "BUY":
        stop_loss = entry - risk_per_share
        target = entry + risk_per_share * rr_target
    else:
        stop_loss = entry + risk_per_share
        target = entry - risk_per_share * rr_target

    if stop_loss <= 0 or target <= 0:
        return None

    return {
        "entry": entry, "stop_loss": float(stop_loss), "target": float(target),
        "risk_per_share": risk_per_share, "reward_per_share": risk_per_share * rr_target,
        "risk_reward_ratio": rr_target,
        "risk_pct": float(risk_per_share / entry * 100),
        "reward_pct": float(risk_per_share * rr_target / entry * 100),
    }


def analyze_one_ticker(company: dict, session_date: str, rr_target: float, enabled_models: dict):
    """Ensures data is current for one ticker, scores it, and returns a
    result dict ready for both DB storage and UI rendering. Returns None
    if insufficient data is available (ticker is skipped, not crashed on)."""
    yf_ticker = company["yf_ticker"]

    if not downloader.ensure_daily_history(yf_ticker, session_date):
        return None

    df = downloader.load_daily_dataframe(yf_ticker)
    if df is None or len(df) < 30:
        return None

    ind_df = indicators.calculate_indicators(df)
    components = ranking.score_all_models(ind_df)
    final_score, confidence, label, reasons = ranking.combine_scores(components, enabled_models)

    last = ind_df.iloc[-1]
    prev_close = ind_df.iloc[-2]["Close"] if len(ind_df) > 1 else last["Close"]
    change_pct = ((last["Close"] - prev_close) / prev_close * 100) if prev_close else 0.0

    trade_levels = compute_trade_levels(ind_df, label, rr_target)

    return {
        "yf_ticker": yf_ticker,
        "ticker": company["symbol"],
        "name": company.get("name", company["symbol"]),
        "exchange": company["exchange"],
        "price": float(last["Close"]),
        "change_pct": float(change_pct),
        "score": final_score,
        "confidence": confidence,
        "label": label,
        "reasons": reasons,
        "trade_levels": trade_levels,
        "tf_components": {"1D": components},  # kept as {'1D': ...} for UI compatibility
        "data": {"1D": ind_df},
        "timeframes_available": ["1D"],
        "last_daily_date": ind_df.index[-1],
        "session_date": session_date,
    }


def run_scan(companies: list, session_date: str, rr_target: float, enabled_models: dict,
             max_workers: int = 10, progress_callback=None) -> tuple:
    """Scans the given companies concurrently, persists results to DB, and
    returns (results: list[dict], skipped: list[str])."""
    results, skipped = [], []
    enabled_key = _enabled_models_cache_key(enabled_models)
    total = len(companies)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_company = {
            executor.submit(analyze_one_ticker, c, session_date, rr_target, enabled_models): c
            for c in companies
        }
        done_count = 0
        for future in as_completed(future_to_company):
            company = future_to_company[future]
            done_count += 1
            if progress_callback:
                progress_callback(done_count, total)
            try:
                res = future.result()
            except Exception:
                res = None
            if res is None:
                skipped.append(company["symbol"])
                continue
            results.append(res)
            db.upsert_scan_result({
                "yf_ticker": res["yf_ticker"], "scan_date": session_date,
                "exchange": res["exchange"], "symbol": res["ticker"],
                "price": res["price"], "change_pct": res["change_pct"],
                "score": res["score"], "confidence": res["confidence"], "label": res["label"],
                "reasons_json": json.dumps(res["reasons"]),
                "trade_levels_json": json.dumps(res["trade_levels"]),
                "enabled_models_json": enabled_key,
            })

    db.set_meta(f"last_scan_completed:{enabled_key}", session_date)
    return results, skipped


def load_cached_scan(session_date: str, enabled_models: dict) -> list:
    """Loads already-scored results straight from DB — no network, no
    recomputation. Returns result dicts normalized to the SAME schema as
    analyze_one_ticker() (notably 'ticker' not 'symbol', plus
    'session_date'), so the UI layer can treat cached and freshly-scanned
    results identically. Does NOT include the full chart-ready DataFrame
    ('data'/'tf_components') — those are reloaded on demand only when a
    user inspects a specific stock, to keep this fast."""
    enabled_key = _enabled_models_cache_key(enabled_models)
    rows = db.get_scan_results(session_date)
    out = []
    for r in rows:
        if r["enabled_models"] != json.loads(enabled_key):
            continue
        out.append({
            "yf_ticker": r["yf_ticker"],
            "ticker": r["symbol"],
            "exchange": r["exchange"],
            "price": r["price"],
            "change_pct": r["change_pct"],
            "score": r["score"],
            "confidence": r["confidence"],
            "label": r["label"],
            "reasons": r["reasons"],
            "trade_levels": r["trade_levels"],
            "session_date": session_date,
        })
    return out


def get_or_run_scan(companies: list, session_date: str, rr_target: float, enabled_models: dict,
                     force_refresh: bool = False, max_workers: int = 10, progress_callback=None):
    """Top-level entry point: returns (results, skipped, source_label) using
    cached DB data whenever possible, only hitting the network when the
    session's data genuinely isn't there yet."""
    if not force_refresh and is_scan_fresh(session_date, enabled_models):
        cached = load_cached_scan(session_date, enabled_models)
        if cached:
            return cached, [], f"Loaded from local database (session {session_date}, no network calls)"

    results, skipped = run_scan(
        companies, session_date, rr_target, enabled_models,
        max_workers=max_workers, progress_callback=progress_callback,
    )
    return results, skipped, f"Freshly scanned and cached for session {session_date}"
