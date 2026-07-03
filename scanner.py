"""
scanner.py — Top-level orchestration: full universe + daily cache.
"""
import database as db
import universe
import cache


def get_universe() -> tuple:
    return universe.get_master_universe(force_live_refresh=False)


def run_full_scan(companies: list, rr_target: float, enabled_models: dict,
                  force_refresh: bool = False, max_workers: int = 15,
                  progress_callback=None) -> dict:
    session_date = cache.get_effective_session_date()
    results, skipped, source_label = cache.get_or_run_scan(
        companies, session_date, rr_target, enabled_models,
        force_refresh=force_refresh, max_workers=max_workers,
        progress_callback=progress_callback,
    )
    ranked = sorted(results, key=lambda r: r["score"], reverse=True)
    return {
        "session_date": session_date,
        "results": results,
        "skipped": skipped,
        "ranked": ranked,
        "top_up": ranked[:10],
        "top_down": sorted(results, key=lambda r: r["score"])[:10],
        "source_label": source_label,
        "total_companies": len(companies),
    }


def get_db_stats() -> dict:
    return {
        "company_count": db.company_count(),
        "last_universe_refresh": db.get_meta("last_universe_refresh", "never"),
    }
