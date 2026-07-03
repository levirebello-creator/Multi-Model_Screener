"""
cache.py — One-time daily EOD scan orchestration.

KEY BEHAVIOUR
─────────────
· Scan runs ONCE per EOD session date, for a given model-toggle config.
· Results saved to SQLite incrementally as each ticker finishes.
· If interrupted mid-scan, next load RESUMES from where it stopped.
· Every subsequent load that same day loads instantly from SQLite.
· Next trading day, session date changes → fresh scan triggered.

NO LIVE DATA — yfinance .history(interval="1d") is EOD-only only.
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


def _models_key(enabled_models: dict) -> str:
    return json.dumps(dict(sorted(enabled_models.items())))


def is_scan_complete(session_date: str, enabled_models: dict) -> bool:
    key = db.get_meta(f"full_scan_complete:{_models_key(enabled_models)}")
    return key == session_date


def partial_scan_count(session_date: str, enabled_models: dict) -> int:
    rows = db.get_scan_results(session_date)
    mk = json.loads(_models_key(enabled_models))
    return sum(1 for r in rows if r.get("enabled_models") == mk)


def compute_trade_levels(daily_df, label: str, rr_target: float = 2.0):
    if daily_df is None or len(daily_df) < 20 or label == "HOLD":
        return None
    last = daily_df.iloc[-1]
    entry = float(last["Close"])
    atr = last["ATR14"]
    if pd.isna(atr) or atr <= 0:
        return None
    risk = 1.5 * float(atr)
    if label == "BUY":
        sl, tgt = entry - risk, entry + risk * rr_target
    else:
        sl, tgt = entry + risk, entry - risk * rr_target
    if sl <= 0 or tgt <= 0:
        return None
    return {
        "entry": entry, "stop_loss": float(sl), "target": float(tgt),
        "risk_per_share": risk, "reward_per_share": risk * rr_target,
        "risk_reward_ratio": rr_target,
        "risk_pct": float(risk / entry * 100),
        "reward_pct": float(risk * rr_target / entry * 100),
    }


def analyze_one_ticker(company: dict, session_date: str,
                       rr_target: float, enabled_models: dict):
    yf_ticker = company["yf_ticker"]
    if not downloader.ensure_daily_history(yf_ticker, session_date):
        return None
    df = downloader.load_daily_dataframe(yf_ticker)
    if df is None or len(df) < 30:
        return None
    ind_df = indicators.calculate_indicators(df)
    components = ranking.score_all_models(ind_df)
    score, confidence, label, reasons = ranking.combine_scores(components, enabled_models)
    last = ind_df.iloc[-1]
    prev = ind_df.iloc[-2]["Close"] if len(ind_df) > 1 else last["Close"]
    change_pct = ((last["Close"] - prev) / prev * 100) if prev else 0.0
    return {
        "yf_ticker": yf_ticker,
        "ticker": company["symbol"],
        "name": company.get("name", company["symbol"]),
        "exchange": company.get("exchange", "NSE"),
        "price": float(last["Close"]),
        "change_pct": float(change_pct),
        "score": score,
        "confidence": confidence,
        "label": label,
        "reasons": reasons,
        "trade_levels": compute_trade_levels(ind_df, label, rr_target),
        "tf_components": {"1D": components},
        "data": {"1D": ind_df},
        "timeframes_available": ["1D"],
        "last_daily_date": ind_df.index[-1],
        "session_date": session_date,
    }


def _already_scanned_tickers(session_date: str, enabled_models: dict) -> set:
    rows = db.get_scan_results(session_date)
    mk = json.loads(_models_key(enabled_models))
    return {r["yf_ticker"] for r in rows if r.get("enabled_models") == mk}


def _db_row_to_result(r: dict, session_date: str) -> dict:
    return {
        "yf_ticker": r["yf_ticker"],
        "ticker": r["symbol"],
        "exchange": r.get("exchange", "NSE"),
        "price": r["price"],
        "change_pct": r["change_pct"],
        "score": r["score"],
        "confidence": r["confidence"],
        "label": r["label"],
        "reasons": r["reasons"],
        "trade_levels": r["trade_levels"],
        "session_date": session_date,
    }


def load_full_scan_from_db(session_date: str, enabled_models: dict) -> list:
    rows = db.get_scan_results(session_date)
    mk = json.loads(_models_key(enabled_models))
    return [_db_row_to_result(r, session_date)
            for r in rows if r.get("enabled_models") == mk]


def run_full_scan(companies: list, session_date: str, rr_target: float,
                  enabled_models: dict, max_workers: int = 15,
                  progress_callback=None) -> tuple:
    """
    Scans all companies concurrently. Already-scanned tickers (from a
    prior partial/interrupted run today) are skipped automatically.
    Results are saved to SQLite immediately as each ticker finishes.
    """
    models_key_str = _models_key(enabled_models)
    done_set = _already_scanned_tickers(session_date, enabled_models)
    pending = [c for c in companies if c["yf_ticker"] not in done_set]
    already_done = len(done_set)
    total = len(companies)

    results: list = []
    skipped: list = []

    # Pre-load already-done results from DB
    if done_set:
        cached_rows = db.get_scan_results(session_date)
        mk = json.loads(models_key_str)
        for r in cached_rows:
            if r.get("enabled_models") == mk:
                results.append(_db_row_to_result(r, session_date))

    if not pending:
        db.set_meta(f"full_scan_complete:{models_key_str}", session_date)
        return results, skipped

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(
                analyze_one_ticker, c, session_date, rr_target, enabled_models
            ): c
            for c in pending
        }
        completed = already_done
        for future in as_completed(future_map):
            company = future_map[future]
            completed += 1
            if progress_callback:
                progress_callback(completed, total)
            try:
                res = future.result()
            except Exception:
                res = None

            if res is None:
                skipped.append(company["symbol"])
                continue

            results.append(res)
            db.upsert_scan_result({
                "yf_ticker": res["yf_ticker"],
                "scan_date": session_date,
                "exchange": res["exchange"],
                "symbol": res["ticker"],
                "price": res["price"],
                "change_pct": res["change_pct"],
                "score": res["score"],
                "confidence": res["confidence"],
                "label": res["label"],
                "reasons_json": json.dumps(res["reasons"]),
                "trade_levels_json": json.dumps(res["trade_levels"]),
                "enabled_models_json": models_key_str,
            })

    db.set_meta(f"full_scan_complete:{models_key_str}", session_date)
    return results, skipped


def get_or_run_scan(companies: list, session_date: str, rr_target: float,
                    enabled_models: dict, force_refresh: bool = False,
                    max_workers: int = 15, progress_callback=None) -> tuple:
    """
    Main entry point called by scanner.py.
    · Full scan in DB and complete  → load instantly (zero network calls)
    · Partial scan exists           → resume from where it stopped
    · No scan yet                   → run full scan from scratch
    · force_refresh=True            → clear and rescan everything
    """
    models_key_str = _models_key(enabled_models)

    if force_refresh:
        db.clear_scan_results(session_date)
        db.set_meta(f"full_scan_complete:{models_key_str}", "")

    if is_scan_complete(session_date, enabled_models) and not force_refresh:
        cached = load_full_scan_from_db(session_date, enabled_models)
        if cached:
            return cached, [], (
                f"Loaded from local database — {len(cached)} stocks "
                f"(session {session_date}, zero network calls)"
            )

    partial = partial_scan_count(session_date, enabled_models)
    resume_label = (
        f"Resuming scan — {partial}/{len(companies)} already cached"
        if partial > 0 and not force_refresh
        else f"Running full daily scan — {len(companies)} stocks"
    )

    results, skipped = run_full_scan(
        companies, session_date, rr_target, enabled_models,
        max_workers=max_workers, progress_callback=progress_callback,
    )
    return results, skipped, (
        f"{resume_label} → {len(results)} scored, {len(skipped)} skipped"
    )
