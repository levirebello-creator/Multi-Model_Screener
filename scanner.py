"""
scanner.py — Top-level scan orchestration: combines the master universe
with the EOD cache layer to produce a ranked result set for the UI.
"""

import database as db
import universe
import cache


def get_universe(force_live_refresh: bool = False, scan_limit: int = None) -> tuple:
    """Returns (companies: list[dict], label: str). If scan_limit is given,
    truncates the returned list (universe refresh/storage is unaffected —
    only the in-memory list handed to the scanner is limited)."""
    companies, label = universe.get_master_universe(force_live_refresh=force_live_refresh)
    if scan_limit is not None:
        companies = companies[:scan_limit]
    return companies, label


def run_full_scan(companies: list, rr_target: float, enabled_models: dict,
                   force_refresh: bool = False, max_workers: int = 10,
                   progress_callback=None) -> dict:
    """Runs (or loads cached) EOD scan for the given companies and returns
    a structured summary: results, skipped, ranked up/down lists, and
    metadata about the session/source."""
    session_date = cache.get_effective_session_date()
    results, skipped, source_label = cache.get_or_run_scan(
        companies, session_date, rr_target, enabled_models,
        force_refresh=force_refresh, max_workers=max_workers,
        progress_callback=progress_callback,
    )

    ranked = sorted(results, key=lambda r: r["score"], reverse=True)
    top_up = ranked[:10]
    top_down = sorted(results, key=lambda r: r["score"])[:10]

    return {
        "session_date": session_date,
        "results": results,
        "skipped": skipped,
        "ranked": ranked,
        "top_up": top_up,
        "top_down": top_down,
        "source_label": source_label,
        "total_companies": len(companies),
    }


def get_db_stats() -> dict:
    return {
        "company_count": db.company_count(),
        "last_universe_refresh": db.get_meta("last_universe_refresh", "never"),
    }
