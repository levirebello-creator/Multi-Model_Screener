"""
main.py — IndiaPulse Screener: EOD Indian Stock Analysis Platform.

UI/orchestration layer. All data access goes through database.py /
cache.py / scanner.py — this module only renders.

EDUCATIONAL TOOL ONLY — NOT FINANCIAL ADVICE. No guarantee of future
performance is implied or claimed.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import database as db
import downloader
import indicators as ind_mod
import portfolio
import ranking
import scanner
import utils

GREEN = "#2ecc71"
RED = "#e74c3c"
GRAY = "#9aa0a8"

CUSTOM_CSS = """
<style>
    .stApp { background-color: #0e1117; }
    h1 { font-weight: 600; letter-spacing: -0.5px; margin-bottom: 0; }
    .disclaimer {
        color: #8b8f98; font-size: 0.82rem; padding: 6px 0 18px 0;
        border-bottom: 1px solid #1f2430; margin-bottom: 18px;
    }
    div[data-testid="stMetricValue"] { font-size: 1.4rem; }
    .reason-line { font-size: 0.85rem; color: #c9cdd4; padding: 2px 0; }
    section[data-testid="stSidebar"] { background-color: #0a0c10; }
    [data-testid="stSidebarCollapseButton"] { display: none !important; }
</style>
"""


def results_to_table(results: list):
    rows = []
    for r in results:
        rows.append({
            "Ticker": r["ticker"], "Exch": r.get("exchange", "NSE"),
            "Price (₹)": round(r["price"], 2), "1D Chg %": round(r["change_pct"], 2),
            "Signal": r["label"], "Score": round(r["score"], 1),
            "Confidence": round(r["confidence"], 0),
            "Top Reason": r["reasons"][0][0] if r["reasons"] else "—",
        })
    return pd.DataFrame(rows)


def trade_levels_line(result: dict) -> str:
    tl = result.get("trade_levels")
    if result["label"] == "HOLD" or tl is None:
        return ""
    return (
        f"<div class='reason-line'>🎯 Entry ₹{tl['entry']:.2f} · SL ₹{tl['stop_loss']:.2f} "
        f"· Target ₹{tl['target']:.2f} · R:R {tl['risk_reward_ratio']:.1f}:1</div>"
    )


def render_trade_levels(result: dict):
    tl = result.get("trade_levels")
    label = result["label"]
    if label == "HOLD":
        st.caption("No trade setup shown — model signal is neutral (HOLD).")
        return
    if tl is None:
        st.caption("Trade levels unavailable (insufficient ATR data).")
        return
    t1, t2, t3, t4 = st.columns(4)
    t1.metric("Entry (₹)", f"{tl['entry']:.2f}")
    t2.metric("Stop-Loss (₹)", f"{tl['stop_loss']:.2f}", f"-{tl['risk_pct']:.1f}% risk")
    t3.metric("Target (₹)", f"{tl['target']:.2f}", f"+{tl['reward_pct']:.1f}% reward")
    t4.metric("Reward:Risk", f"{tl['risk_reward_ratio']:.1f} : 1")
    st.markdown(
        f"<span style='color:{GRAY};font-size:0.78rem'>Heuristic levels — entry at last EOD close, "
        f"stop-loss at 1.5× ATR(14) {'below' if label=='BUY' else 'above'} entry, target at "
        f"{tl['risk_reward_ratio']:.1f}× the risk distance. Not a recommendation.</span>",
        unsafe_allow_html=True,
    )


def render_daily_chart(daily_ind_df, ticker_label: str):
    df = daily_ind_df.tail(150)
    fig = make_subplots(
        rows=3, cols=1, shared_xaxes=True, row_heights=[0.55, 0.22, 0.23],
        vertical_spacing=0.04, subplot_titles=("Daily Price", "RSI (14)", "MACD"),
    )
    fig.add_trace(go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
        name="Price", increasing_line_color=GREEN, decreasing_line_color=RED,
    ), row=1, col=1)
    for col, dash in [("SMA20", "solid"), ("SMA50", "solid"), ("SMA200", "dash"), ("EMA9", "dot"), ("EMA21", "dot")]:
        if col in df.columns:
            fig.add_trace(go.Scatter(x=df.index, y=df[col], name=col, line=dict(width=1, dash=dash)), row=1, col=1)

    if "RSI14" in df.columns:
        fig.add_trace(go.Scatter(x=df.index, y=df["RSI14"], name="RSI14", line=dict(color="#5b9bd5", width=1.3)), row=2, col=1)
        fig.add_hline(y=70, line_dash="dot", line_color=RED, opacity=0.5, row=2, col=1)
        fig.add_hline(y=30, line_dash="dot", line_color=GREEN, opacity=0.5, row=2, col=1)

    if "MACD" in df.columns:
        fig.add_trace(go.Scatter(x=df.index, y=df["MACD"], name="MACD", line=dict(color="#5b9bd5", width=1.2)), row=3, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df["MACD_SIGNAL"], name="Signal", line=dict(color="#e8a33d", width=1.2)), row=3, col=1)
        colors = [GREEN if v >= 0 else RED for v in df["MACD_HIST"]]
        fig.add_trace(go.Bar(x=df.index, y=df["MACD_HIST"], name="Hist", marker_color=colors, opacity=0.5), row=3, col=1)

    fig.update_layout(
        template="plotly_dark", height=560, showlegend=True,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        xaxis_rangeslider_visible=False, title=f"{ticker_label} — Daily EOD",
    )
    st.plotly_chart(fig, width='stretch')


def render_per_model_breakdown(components: dict, enabled_models: dict):
    active_models = [m for m in ["trend", "breakout", "pullback", "reversion"] if enabled_models.get(m, True)]
    if not active_models:
        st.caption("No scoring models enabled — turn at least one on in the sidebar.")
        return
    tabs = st.tabs([ranking.MODEL_INFO[m] for m in active_models])
    for tab, model_key in zip(tabs, active_models):
        with tab:
            score, reasons = components.get(model_key, (0.0, []))
            color = GREEN if score > 0 else (RED if score < 0 else GRAY)
            st.markdown(f"**Daily** — <span style='color:{color}'>score {score:+.0f}</span>", unsafe_allow_html=True)
            if reasons:
                for text, weight in reasons:
                    st.markdown(f"<div class='reason-line'>• {text}</div>", unsafe_allow_html=True)
            else:
                st.caption("No signal from this model.")

    if enabled_models.get("multi_horizon", True):
        st.divider()
        mh_score, mh_reasons = components.get("multi_horizon", (0.0, []))
        color = GREEN if mh_score > 0 else (RED if mh_score < 0 else GRAY)
        st.markdown(
            f"**{ranking.MODEL_INFO['multi_horizon']}** — <span style='color:{color}'>score {mh_score:+.0f}</span>",
            unsafe_allow_html=True,
        )
        if mh_reasons:
            for text, weight in mh_reasons:
                st.markdown(f"<div class='reason-line'>• {text}</div>", unsafe_allow_html=True)
        else:
            st.caption("Short/medium/long-term horizons show no clear agreement.")


def render_inspect_panel(result: dict, enabled_models: dict, rr_target: float):
    yf_ticker = result["yf_ticker"]
    df = downloader.load_daily_dataframe(yf_ticker)
    if df is None or len(df) < 30:
        st.warning("Not enough daily history available to inspect this stock.")
        return
    ind_df = ind_mod.calculate_indicators(df)
    components = ranking.score_all_models(ind_df)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Price (₹)", f"{result['price']:.2f}", f"{result['change_pct']:+.2f}%")
    c2.metric("Signal", result["label"])
    c3.metric("Confluence Score", f"{result['score']:.1f}")
    c4.metric("Confidence", f"{result['confidence']:.0f}/100")

    st.markdown(
        f"<span style='color:{GRAY};font-size:0.8rem'>{result.get('exchange','NSE')} · "
        f"EOD session: {result.get('session_date', ind_df.index[-1].strftime('%Y-%m-%d'))} · "
        f"{len(df)} daily candles in local database</span>",
        unsafe_allow_html=True,
    )

    in_pf = portfolio.is_in_portfolio(yf_ticker)
    pf_col1, _ = st.columns([1, 4])
    with pf_col1:
        if in_pf:
            if st.button("★ Remove from Watchlist", key=f"rm_{yf_ticker}"):
                portfolio.remove(yf_ticker)
                st.rerun()
        else:
            if st.button("☆ Add to Watchlist", key=f"add_{yf_ticker}"):
                portfolio.add(yf_ticker, result["ticker"])
                st.rerun()

    st.markdown("##### Heuristic Trade Levels")
    render_trade_levels(result)

    render_daily_chart(ind_df, f"{result['ticker']} ({result.get('exchange','NSE')})")

    with st.expander("📋 Combined model breakdown & ranked reasons", expanded=False):
        if result["reasons"]:
            for text, weight in result["reasons"]:
                st.markdown(f"<div class='reason-line'>• {text} <span style='color:#5b6270'>(weight {weight})</span></div>", unsafe_allow_html=True)
        else:
            st.write("No strong signals detected — models are conflicting or data is limited.")

    with st.expander("🔬 Per-model breakdown (inspect individually)", expanded=False):
        render_per_model_breakdown(components, enabled_models)

    with st.expander("🕯️ Recent candles (daily)", expanded=False):
        recent = df.tail(15)[["Open", "High", "Low", "Close", "Volume"]].copy().round(2)
        recent.index = recent.index.strftime("%d %b %Y")
        st.dataframe(recent, width='stretch')


def main():
    st.set_page_config(page_title="IndiaPulse Screener", layout="wide", initial_sidebar_state="expanded")
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    db.init_db()

    st.markdown("<h1>📊 IndiaPulse Screener</h1>", unsafe_allow_html=True)
    st.caption("End-of-Day multi-model confluence platform for Indian equities (NSE & BSE).")
    st.markdown(
        "<div class='disclaimer'>⚠️ Educational tool only. This platform uses completed daily "
        "candles only (no live/intraday data). Signals are rule-based heuristic model scores — "
        "they do not predict the market with certainty and are <b>not financial advice</b>.</div>",
        unsafe_allow_html=True,
    )

    session_date = utils.get_last_completed_session_date()
    phase_label = utils.market_phase_label()

    with st.sidebar:
        st.subheader("Universe")
        db_stats = scanner.get_db_stats()
        st.caption(f"📦 {db_stats['company_count']} companies in local database "
                   f"· last universe refresh: {db_stats['last_universe_refresh']}")

        refresh_universe = st.button("🔄 Refresh Universe (NSE+BSE)", width='stretch',
                                      help="Re-fetches the live NSE & BSE listings. Falls back "
                                           "automatically to the existing database if unreachable.")

        scan_max = max(db_stats["company_count"], 100) if db_stats["company_count"] else 200
        max_scan_default = min(60, scan_max) if scan_max else 30
        scan_limit = st.slider(
            "Stocks to scan this run", min_value=10, max_value=scan_max,
            value=max_scan_default, step=10,
            help="Caps how many companies are analyzed in this run. The full universe is still "
                 "stored in the database regardless of this setting.",
        )

        st.divider()
        st.subheader("Models")
        st.caption("Pick which models feed the confluence score. All models now run on Daily "
                    "EOD data only.")
        enabled_models = {}
        for key, display_label in ranking.MODEL_INFO.items():
            enabled_models[key] = st.toggle(display_label, value=True, key=f"model_toggle_{key}")

        st.divider()
        rr_target = st.select_slider(
            "Target Reward:Risk", options=[1.5, 2.0, 2.5, 3.0], value=2.0,
            help="Used to compute the heuristic target distance from the ATR-based stop-loss.",
        )
        force_refresh = st.button("♻️ Force Re-Scan (ignore cache)", width='stretch',
                                   help="Recomputes scores for this session even if already cached.")

        st.divider()
        st.subheader("Inspect a Stock")
        custom_ticker = st.text_input("Enter any NSE/BSE ticker",
                                       placeholder="e.g. RELIANCE, TCS, or RELIANCE.BO")

        st.divider()
        st.subheader("★ Watchlist")
        pf_items = portfolio.enrich_with_latest_scan(session_date)
        if pf_items:
            for item in pf_items:
                score_txt = f"{item['score']:.0f}" if item["score"] is not None else "—"
                st.caption(f"**{item['symbol']}** · {item['label']} · score {score_txt}")
        else:
            st.caption("No stocks saved yet. Add some from the Inspect panel below.")

    scoring_models_enabled = any(enabled_models[m] for m in ["trend", "breakout", "pullback", "reversion"])
    if not scoring_models_enabled:
        st.warning("⚠️ All scoring models are turned off in the sidebar. Enable at least one "
                   "to get a ranked scan.")
        return

    st.markdown(
        f"**{phase_label}**  ·  EOD session in use: **{session_date}**  ·  "
        f"As of {utils.now_ist().strftime('%d %b %Y, %H:%M IST')}"
    )

    companies, universe_label = scanner.get_universe(force_live_refresh=refresh_universe, scan_limit=scan_limit)
    st.caption(f"Universe source: {universe_label}")

    if not companies:
        st.error("No companies available to scan. Try Refresh Universe.")
        return

    progress_bar = st.progress(0.0, text="Preparing scan...")

    def _progress(done, total):
        progress_bar.progress(min(done / total, 1.0), text=f"Scanning {done}/{total}...")

    with st.spinner("Loading EOD data and scoring universe..."):
        summary = scanner.run_full_scan(
            companies, rr_target, enabled_models,
            force_refresh=force_refresh, progress_callback=_progress,
        )
    progress_bar.empty()
    st.caption(f"📡 {summary['source_label']}")

    results, skipped = summary["results"], summary["skipped"]
    if not results:
        st.error("No data could be retrieved for the selected universe. This may be a temporary "
                  "data-source issue — try again in a moment.")
        return

    if skipped:
        st.caption(f"⚠️ Skipped {len(skipped)} ticker(s) due to insufficient or unavailable data: "
                    f"{', '.join(skipped[:12])}{'...' if len(skipped) > 12 else ''}")

    top_up, top_down = summary["top_up"], summary["top_down"]
    col_up, col_down = st.columns(2)

    with col_up:
        st.markdown(f"<h3 style='color:{GREEN}'>▲ Top 10 — Upside Candidates</h3>", unsafe_allow_html=True)
        st.dataframe(results_to_table(top_up), width='stretch', hide_index=True,
                     column_config={
                         "Score": st.column_config.NumberColumn(format="%.1f"),
                         "Confidence": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f"),
                     })
        for r in top_up[:5]:
            with st.expander(f"Why {r['ticker']} ({r.get('exchange','NSE')})?"):
                for text, weight in r["reasons"][:5]:
                    st.markdown(f"<div class='reason-line'>• {text}</div>", unsafe_allow_html=True)
                tl_line = trade_levels_line(r)
                if tl_line:
                    st.markdown(tl_line, unsafe_allow_html=True)

    with col_down:
        st.markdown(f"<h3 style='color:{RED}'>▼ Top 10 — Downside Candidates</h3>", unsafe_allow_html=True)
        st.dataframe(results_to_table(top_down), width='stretch', hide_index=True,
                     column_config={
                         "Score": st.column_config.NumberColumn(format="%.1f"),
                         "Confidence": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f"),
                     })
        for r in top_down[:5]:
            with st.expander(f"Why {r['ticker']} ({r.get('exchange','NSE')})?"):
                for text, weight in r["reasons"][:5]:
                    st.markdown(f"<div class='reason-line'>• {text}</div>", unsafe_allow_html=True)
                tl_line = trade_levels_line(r)
                if tl_line:
                    st.markdown(tl_line, unsafe_allow_html=True)

    st.divider()
    st.subheader("🔎 Inspect a Stock")

    results_by_ticker = {r["ticker"]: r for r in results}
    if custom_ticker.strip():
        cleaned = custom_ticker.strip().upper().replace(".NS", "").replace(".BO", "")
        inspect_result = results_by_ticker.get(cleaned)
        if inspect_result is None:
            with st.spinner(f"Fetching {custom_ticker.upper()}..."):
                yf_ticker = custom_ticker.strip().upper()
                if not (yf_ticker.endswith(".NS") or yf_ticker.endswith(".BO")):
                    yf_ticker = f"{yf_ticker}.NS"
                company = {"yf_ticker": yf_ticker, "symbol": cleaned,
                           "name": cleaned, "exchange": "BSE" if yf_ticker.endswith(".BO") else "NSE"}
                from cache import analyze_one_ticker
                inspect_result = analyze_one_ticker(company, session_date, rr_target, enabled_models)
        if inspect_result is None:
            st.warning(f"Could not retrieve usable data for '{custom_ticker.upper()}'. "
                       f"Check the symbol or try again later.")
        else:
            render_inspect_panel(inspect_result, enabled_models, rr_target)
    else:
        default_pool = summary["ranked"] if summary["ranked"] else results
        choice = st.selectbox("Or pick from scanned stocks", [r["ticker"] for r in default_pool])
        render_inspect_panel(results_by_ticker[choice], enabled_models, rr_target)


if __name__ == "__main__":
    main()
