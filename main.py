"""
main.py — IndiaPulse Screener: EOD Indian Stock Analysis Platform.

EDUCATIONAL TOOL ONLY — NOT FINANCIAL ADVICE.
No live / intraday data is used anywhere in this application.
All analysis is based on completed daily (EOD) candles only.
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import cache
import database as db
import downloader
import indicators as ind_mod
import portfolio
import ranking
import scanner
import universe
import utils

GREEN  = "#2ecc71"
RED    = "#e74c3c"
GRAY   = "#9aa0a8"
YELLOW = "#f39c12"

CUSTOM_CSS = """
<style>
    .stApp { background-color: #0e1117; }
    h1 { font-weight: 600; letter-spacing: -0.5px; margin-bottom: 0; }
    .disclaimer {
        color: #8b8f98; font-size: 0.82rem; padding: 6px 0 16px 0;
        border-bottom: 1px solid #1f2430; margin-bottom: 16px;
    }
    div[data-testid="stMetricValue"] { font-size: 1.4rem; }
    .reason-line { font-size: 0.85rem; color: #c9cdd4; padding: 2px 0; }
    section[data-testid="stSidebar"] { background-color: #0a0c10; }
    [data-testid="stSidebarCollapseButton"] { display: none !important; }
    .scan-status-box {
        background: #131720; border: 1px solid #1f2430;
        border-radius: 8px; padding: 12px 16px; margin-bottom: 14px;
        font-size: 0.88rem; color: #c9cdd4;
    }
</style>
"""


# ── helpers ───────────────────────────────────────────────────────────────

def results_to_table(results: list) -> pd.DataFrame:
    rows = []
    for r in results:
        rows.append({
            "Ticker":    r["ticker"],
            "Exch":      r.get("exchange", "NSE"),
            "Price (₹)": round(r["price"], 2),
            "1D Chg %":  round(r["change_pct"], 2),
            "Signal":    r["label"],
            "Score":     round(r["score"], 1),
            "Confidence": round(r["confidence"], 0),
            "Top Reason": r["reasons"][0][0] if r["reasons"] else "—",
        })
    return pd.DataFrame(rows)


def trade_levels_line(result: dict) -> str:
    tl = result.get("trade_levels")
    if result["label"] == "HOLD" or not tl:
        return ""
    return (
        f"<div class='reason-line'>🎯 Entry ₹{tl['entry']:.2f} · "
        f"SL ₹{tl['stop_loss']:.2f} · Target ₹{tl['target']:.2f} · "
        f"R:R {tl['risk_reward_ratio']:.1f}:1</div>"
    )


def render_trade_levels(result: dict):
    tl  = result.get("trade_levels")
    lbl = result["label"]
    if lbl == "HOLD":
        st.caption("No trade setup — signal is neutral (HOLD).")
        return
    if not tl:
        st.caption("Trade levels unavailable (insufficient ATR data).")
        return
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Entry (₹)",      f"{tl['entry']:.2f}")
    c2.metric("Stop-Loss (₹)",  f"{tl['stop_loss']:.2f}",
              f"-{tl['risk_pct']:.1f}% risk")
    c3.metric("Target (₹)",     f"{tl['target']:.2f}",
              f"+{tl['reward_pct']:.1f}% reward")
    c4.metric("Reward:Risk",    f"{tl['risk_reward_ratio']:.1f} : 1")
    st.markdown(
        f"<span style='color:{GRAY};font-size:0.78rem'>"
        f"Entry = last EOD close · SL = 1.5×ATR(14) "
        f"{'below' if lbl=='BUY' else 'above'} entry · "
        f"Target = {tl['risk_reward_ratio']:.1f}× risk. "
        f"Not a recommendation — adjust to your own risk tolerance.</span>",
        unsafe_allow_html=True,
    )


def render_daily_chart(ind_df, ticker_label: str):
    df = ind_df.tail(150)
    fig = make_subplots(
        rows=3, cols=1, shared_xaxes=True,
        row_heights=[0.55, 0.22, 0.23], vertical_spacing=0.04,
        subplot_titles=("Daily Price", "RSI (14)", "MACD"),
    )
    fig.add_trace(go.Candlestick(
        x=df.index, open=df["Open"], high=df["High"],
        low=df["Low"], close=df["Close"], name="Price",
        increasing_line_color=GREEN, decreasing_line_color=RED,
    ), row=1, col=1)
    for col, dash in [("SMA20","solid"),("SMA50","solid"),
                      ("SMA200","dash"),("EMA9","dot"),("EMA21","dot")]:
        if col in df.columns:
            fig.add_trace(go.Scatter(
                x=df.index, y=df[col], name=col,
                line=dict(width=1, dash=dash)), row=1, col=1)
    if "RSI14" in df.columns:
        fig.add_trace(go.Scatter(
            x=df.index, y=df["RSI14"], name="RSI14",
            line=dict(color="#5b9bd5", width=1.3)), row=2, col=1)
        fig.add_hline(y=70, line_dash="dot", line_color=RED,   opacity=0.5, row=2, col=1)
        fig.add_hline(y=30, line_dash="dot", line_color=GREEN, opacity=0.5, row=2, col=1)
    if "MACD" in df.columns:
        fig.add_trace(go.Scatter(
            x=df.index, y=df["MACD"], name="MACD",
            line=dict(color="#5b9bd5", width=1.2)), row=3, col=1)
        fig.add_trace(go.Scatter(
            x=df.index, y=df["MACD_SIGNAL"], name="Signal",
            line=dict(color="#e8a33d", width=1.2)), row=3, col=1)
        colors = [GREEN if v >= 0 else RED for v in df["MACD_HIST"]]
        fig.add_trace(go.Bar(
            x=df.index, y=df["MACD_HIST"], name="Hist",
            marker_color=colors, opacity=0.5), row=3, col=1)
    fig.update_layout(
        template="plotly_dark", height=560, showlegend=True,
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        xaxis_rangeslider_visible=False,
        title=f"{ticker_label} — Daily EOD",
    )
    st.plotly_chart(fig, width="stretch")


def render_per_model_breakdown(components: dict, enabled_models: dict):
    active = [m for m in ["trend","breakout","pullback","reversion"]
              if enabled_models.get(m, True)]
    if not active:
        st.caption("No scoring models enabled.")
        return
    tabs = st.tabs([ranking.MODEL_INFO[m] for m in active])
    for tab, key in zip(tabs, active):
        with tab:
            score, reasons = components.get(key, (0.0, []))
            color = GREEN if score > 0 else (RED if score < 0 else GRAY)
            st.markdown(
                f"**Daily** — <span style='color:{color}'>score {score:+.0f}</span>",
                unsafe_allow_html=True)
            for text, _ in reasons:
                st.markdown(f"<div class='reason-line'>• {text}</div>",
                            unsafe_allow_html=True)
            if not reasons:
                st.caption("No signal from this model on the daily timeframe.")
    if enabled_models.get("multi_horizon", True):
        st.divider()
        mh_score, mh_reasons = components.get("multi_horizon", (0.0, []))
        color = GREEN if mh_score > 0 else (RED if mh_score < 0 else GRAY)
        st.markdown(
            f"**{ranking.MODEL_INFO['multi_horizon']}** — "
            f"<span style='color:{color}'>score {mh_score:+.0f}</span>",
            unsafe_allow_html=True)
        for text, _ in mh_reasons:
            st.markdown(f"<div class='reason-line'>• {text}</div>",
                        unsafe_allow_html=True)
        if not mh_reasons:
            st.caption("Horizons show no clear agreement.")


def render_inspect_panel(result: dict, enabled_models: dict, rr_target: float):
    yf_ticker = result["yf_ticker"]
    df = downloader.load_daily_dataframe(yf_ticker)
    if df is None or len(df) < 30:
        # Try fetching if not in DB yet (custom ticker inspect path)
        session_date = cache.get_effective_session_date()
        company = {"yf_ticker": yf_ticker,
                   "symbol": result["ticker"],
                   "name":   result.get("name", result["ticker"]),
                   "exchange": result.get("exchange", "NSE")}
        fresh = cache.analyze_one_ticker(company, session_date, rr_target, enabled_models)
        if fresh:
            df = downloader.load_daily_dataframe(yf_ticker)
        if df is None or len(df) < 30:
            st.warning("Not enough daily history available for this stock.")
            return

    ind_df     = ind_mod.calculate_indicators(df)
    components = ranking.score_all_models(ind_df)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Price (₹)",        f"{result['price']:.2f}",
              f"{result['change_pct']:+.2f}%")
    c2.metric("Signal",            result["label"])
    c3.metric("Confluence Score",  f"{result['score']:.1f}")
    c4.metric("Confidence",        f"{result['confidence']:.0f}/100")

    st.markdown(
        f"<span style='color:{GRAY};font-size:0.8rem'>"
        f"{result.get('exchange','NSE')} · "
        f"EOD session: {result.get('session_date', ind_df.index[-1].strftime('%Y-%m-%d'))} · "
        f"{len(df)} daily candles stored</span>",
        unsafe_allow_html=True)

    # Watchlist button
    in_pf = portfolio.is_in_portfolio(yf_ticker)
    col_wl, _ = st.columns([1, 4])
    with col_wl:
        if in_pf:
            if st.button("★ Remove from Watchlist", key=f"rm_{yf_ticker}"):
                portfolio.remove(yf_ticker); st.rerun()
        else:
            if st.button("☆ Add to Watchlist", key=f"add_{yf_ticker}"):
                portfolio.add(yf_ticker, result["ticker"]); st.rerun()

    st.markdown("##### Heuristic Trade Levels")
    render_trade_levels(result)
    render_daily_chart(ind_df, f"{result['ticker']} ({result.get('exchange','NSE')})")

    with st.expander("📋 Combined model breakdown & ranked reasons", expanded=False):
        if result["reasons"]:
            for text, weight in result["reasons"]:
                st.markdown(
                    f"<div class='reason-line'>• {text} "
                    f"<span style='color:#5b6270'>(weight {weight})</span></div>",
                    unsafe_allow_html=True)
        else:
            st.write("No strong signals — models are conflicting or data is limited.")

    with st.expander("🔬 Per-model breakdown", expanded=False):
        render_per_model_breakdown(components, enabled_models)

    with st.expander("🕯️ Recent candles (daily)", expanded=False):
        recent = df.tail(15)[["Open","High","Low","Close","Volume"]].copy().round(2)
        recent.index = recent.index.strftime("%d %b %Y")
        st.dataframe(recent, width="stretch")


# ── main ──────────────────────────────────────────────────────────────────

def main():
    st.set_page_config(
        page_title="IndiaPulse Screener",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    db.init_db()

    # Seed universe on very first run
    if db.company_count() == 0:
        universe.get_master_universe(force_live_refresh=True)

    session_date = utils.get_last_completed_session_date()
    phase_label  = utils.market_phase_label()
    now_str      = utils.now_ist().strftime("%d %b %Y, %H:%M IST")

    # ── SIDEBAR ───────────────────────────────────────────────────────────
    with st.sidebar:
        st.markdown("<h2 style='font-size:1.1rem'>⚙️ Settings</h2>",
                    unsafe_allow_html=True)

        # Universe info
        stats = scanner.get_db_stats()
        st.caption(
            f"📦 **{stats['company_count']} stocks** in universe · "
            f"avg daily volume ≥ 1 lakh · covers Nifty 50 / Next 50 / "
            f"Midcap 150 / Smallcap 250 + additional liquid names"
        )

        st.divider()

        # Models
        st.subheader("Models")
        st.caption(
            "Toggle which models feed the confluence score. "
            "All models use Daily EOD data only — no intraday data."
        )
        enabled_models = {}
        for key, display_label in ranking.MODEL_INFO.items():
            enabled_models[key] = st.toggle(
                display_label, value=True, key=f"mt_{key}")

        st.divider()

        # Risk settings
        rr_target = st.select_slider(
            "Target Reward : Risk",
            options=[1.5, 2.0, 2.5, 3.0], value=2.0,
            help="Heuristic target = risk distance × this multiple.")

        st.divider()

        # Scan control
        force_refresh = st.button(
            "♻️ Force Re-Scan (ignore cache)", width="stretch",
            help="Clears today's cached results and rescans all stocks. "
                 "Takes several minutes.")

        st.divider()

        # Inspect
        st.subheader("Inspect a Stock")
        custom_ticker = st.text_input(
            "Enter NSE ticker",
            placeholder="e.g. RELIANCE, TCS, INFY")

        st.divider()

        # Watchlist
        st.subheader("★ Watchlist")
        pf_items = portfolio.enrich_with_latest_scan(session_date)
        if pf_items:
            for item in pf_items:
                s = f"{item['score']:.0f}" if item["score"] is not None else "—"
                st.caption(f"**{item['symbol']}** · {item['label']} · score {s}")
        else:
            st.caption("Empty — add stocks from the Inspect panel below.")

    # ── HEADER ────────────────────────────────────────────────────────────
    st.markdown("<h1>📊 IndiaPulse Screener</h1>", unsafe_allow_html=True)
    st.caption(
        "End-of-Day multi-model confluence platform for Indian equities (NSE). "
        "No live or intraday data — completed daily candles only."
    )
    st.markdown(
        "<div class='disclaimer'>⚠️ Educational tool only. Signals are "
        "rule-based heuristic model scores derived from historical price "
        "and volume data. They do not predict the market with certainty "
        "and are <b>not financial advice</b>.</div>",
        unsafe_allow_html=True)

    # Guard: at least one scoring model must be on
    scoring_on = any(
        enabled_models[m] for m in ["trend","breakout","pullback","reversion"])
    if not scoring_on:
        st.warning(
            "⚠️ All scoring models are off. Enable at least one "
            "(Trend / Breakout / Pullback / Mean-Reversion) to run a scan.")
        return

    # ── SCAN STATUS BOX ───────────────────────────────────────────────────
    companies, uni_label = scanner.get_universe()
    partial_done = cache.partial_scan_count(session_date, enabled_models)
    is_complete  = cache.is_scan_complete(session_date, enabled_models)

    if is_complete and not force_refresh:
        status_color = GREEN
        status_text  = (
            f"✅ Full scan complete — {partial_done} stocks · "
            f"session {session_date} · loaded instantly from database"
        )
    elif partial_done > 0 and not force_refresh:
        status_color = YELLOW
        status_text  = (
            f"⏳ Partial scan — {partial_done}/{len(companies)} stocks done · "
            f"session {session_date} · will resume from where it left off"
        )
    else:
        status_color = GRAY
        status_text  = (
            f"🔄 No scan yet for session {session_date} · "
            f"will scan all {len(companies)} stocks now"
        )

    st.markdown(
        f"<div class='scan-status-box'>"
        f"<span style='color:{status_color}'>{status_text}</span>"
        f"<br><span style='color:#5b6270;font-size:0.8rem'>"
        f"{phase_label} · {now_str} · {uni_label}</span>"
        f"</div>",
        unsafe_allow_html=True)

    # ── RUN SCAN ──────────────────────────────────────────────────────────
    progress_bar = st.progress(0.0, text="Starting scan…")

    def _progress(done: int, total: int):
        pct = min(done / total, 1.0)
        progress_bar.progress(
            pct,
            text=f"Scanning {done}/{total} stocks "
                 f"({pct*100:.0f}%) — results cached as they arrive…")

    with st.spinner("Loading EOD data and scoring stocks…"):
        summary = scanner.run_full_scan(
            companies, rr_target, enabled_models,
            force_refresh=force_refresh,
            progress_callback=_progress,
        )
    progress_bar.empty()

    results  = summary["results"]
    skipped  = summary["skipped"]
    top_up   = summary["top_up"]
    top_down = summary["top_down"]

    st.caption(f"📡 {summary['source_label']}")

    if not results:
        st.error(
            "No data could be retrieved. This may be a temporary "
            "Yahoo Finance rate-limit — wait a few minutes and try again, "
            "or check your internet connection.")
        return

    if skipped:
        st.caption(
            f"⚠️ Skipped {len(skipped)} ticker(s) — insufficient data or "
            f"delisted: {', '.join(skipped[:15])}"
            f"{'…' if len(skipped) > 15 else ''}")

    # ── TOP 10 TABLES ─────────────────────────────────────────────────────
    col_up, col_dn = st.columns(2)
    col_cfg = {
        "Score": st.column_config.NumberColumn(format="%.1f"),
        "Confidence": st.column_config.ProgressColumn(
            min_value=0, max_value=100, format="%.0f"),
    }

    with col_up:
        st.markdown(
            f"<h3 style='color:{GREEN}'>▲ Top 10 — Upside Candidates</h3>",
            unsafe_allow_html=True)
        st.dataframe(results_to_table(top_up),
                     width="stretch", hide_index=True,
                     column_config=col_cfg)
        for r in top_up[:5]:
            with st.expander(f"Why {r['ticker']} ({r.get('exchange','NSE')})?"):
                for text, _ in r["reasons"][:5]:
                    st.markdown(f"<div class='reason-line'>• {text}</div>",
                                unsafe_allow_html=True)
                tl = trade_levels_line(r)
                if tl:
                    st.markdown(tl, unsafe_allow_html=True)

    with col_dn:
        st.markdown(
            f"<h3 style='color:{RED}'>▼ Top 10 — Downside Candidates</h3>",
            unsafe_allow_html=True)
        st.dataframe(results_to_table(top_down),
                     width="stretch", hide_index=True,
                     column_config=col_cfg)
        for r in top_down[:5]:
            with st.expander(f"Why {r['ticker']} ({r.get('exchange','NSE')})?"):
                for text, _ in r["reasons"][:5]:
                    st.markdown(f"<div class='reason-line'>• {text}</div>",
                                unsafe_allow_html=True)
                tl = trade_levels_line(r)
                if tl:
                    st.markdown(tl, unsafe_allow_html=True)

    # ── INSPECT PANEL ─────────────────────────────────────────────────────
    st.divider()
    st.subheader("🔎 Inspect a Stock")

    by_ticker = {r["ticker"]: r for r in results}

    if custom_ticker.strip():
        sym = custom_ticker.strip().upper().replace(".NS","").replace(".BO","")
        inspect_result = by_ticker.get(sym)
        if inspect_result is None:
            # Not in today's scan — fetch on-demand
            yf_ticker = f"{sym}.NS"
            inspect_result = {
                "yf_ticker": yf_ticker, "ticker": sym, "name": sym,
                "exchange": "NSE", "price": 0, "change_pct": 0,
                "score": 0, "confidence": 0, "label": "HOLD",
                "reasons": [], "trade_levels": None,
                "session_date": session_date,
            }
            with st.spinner(f"Fetching {sym}…"):
                company = {"yf_ticker": yf_ticker, "symbol": sym,
                           "name": sym, "exchange": "NSE"}
                fresh = cache.analyze_one_ticker(
                    company, session_date, rr_target, enabled_models)
                if fresh:
                    inspect_result = fresh
                else:
                    st.warning(
                        f"Could not retrieve data for '{sym}'. "
                        f"Check the symbol or try again later.")
                    inspect_result = None
        if inspect_result:
            render_inspect_panel(inspect_result, enabled_models, rr_target)
    else:
        ranked = summary["ranked"]
        choice = st.selectbox(
            "Or pick from today's scanned stocks",
            [r["ticker"] for r in ranked])
        render_inspect_panel(by_ticker[choice], enabled_models, rr_target)


if __name__ == "__main__":
    main()
