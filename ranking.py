"""
ranking.py — Confluence scoring models, redesigned for Daily-only EOD data.

MODEL REDESIGN NOTE: the original app's "Multi-Timeframe Confirmation" model
compared signals across 1H/4H/1D intraday timeframes. Since this is now an
EOD-only platform, that concept is reinterpreted as "Multi-Horizon
Confirmation" — checking whether short (20D), medium (50D), and long (200D)
daily trend horizons agree on direction. This preserves the original
intent (penalize/reward cross-timeframe agreement) using only daily data,
rather than silently dropping the model.

Every model returns (score: float, reasons: list[(text, weight)]).
Positive score = bullish lean, negative = bearish lean.
"""

import numpy as np
import pandas as pd

MODEL_INFO = {
    "trend": "📈 Trend-Following",
    "breakout": "🚀 Breakout",
    "pullback": "↩️ Pullback-to-Trend",
    "reversion": "🔄 Mean-Reversion",
    "multi_horizon": "🧭 Multi-Horizon Confirmation",
}


def score_trend(df: pd.DataFrame):
    if df is None or len(df) < 5:
        return 0.0, []
    last = df.iloc[-1]
    score, reasons = 0.0, []

    if pd.notna(last["SMA50"]):
        if last["Close"] > last["SMA50"]:
            score += 25
            reasons.append(("Price trading above SMA50 (uptrend)", 25))
        else:
            score -= 25
            reasons.append(("Price trading below SMA50 (downtrend)", 25))

    if pd.notna(last["EMA9"]) and pd.notna(last["EMA21"]):
        if last["EMA9"] > last["EMA21"]:
            score += 20
            reasons.append(("EMA9 above EMA21 (bullish short-term bias)", 20))
        else:
            score -= 20
            reasons.append(("EMA9 below EMA21 (bearish short-term bias)", 20))

    if pd.notna(last["ADX14"]) and last["ADX14"] > 20:
        if last["PLUS_DI"] > last["MINUS_DI"]:
            score += 15
            reasons.append((f"ADX {last['ADX14']:.0f} shows trend strength, +DI dominant", 15))
        else:
            score -= 15
            reasons.append((f"ADX {last['ADX14']:.0f} shows trend strength, -DI dominant", 15))

    return score, reasons


def score_breakout(df: pd.DataFrame):
    if df is None or len(df) < 22:
        return 0.0, []
    last = df.iloc[-1]
    prev_res = df["RES20"].iloc[-2]
    prev_sup = df["SUP20"].iloc[-2]
    score, reasons = 0.0, []
    vol_ratio = last["VOL_RATIO"]

    if pd.notna(prev_res) and last["Close"] > prev_res:
        score += 30
        reasons.append(("Price broke above prior 20-day resistance", 30))
        if pd.notna(vol_ratio) and vol_ratio > 1.3:
            score += 15
            reasons.append((f"Breakout backed by volume expansion ({vol_ratio:.1f}x avg)", 15))
    elif pd.notna(prev_sup) and last["Close"] < prev_sup:
        score -= 30
        reasons.append(("Price broke below prior 20-day support", 30))
        if pd.notna(vol_ratio) and vol_ratio > 1.3:
            score -= 15
            reasons.append((f"Breakdown backed by volume expansion ({vol_ratio:.1f}x avg)", 15))

    return score, reasons


def score_pullback(df: pd.DataFrame):
    if df is None or len(df) < 22:
        return 0.0, []
    last = df.iloc[-1]
    score, reasons = 0.0, []

    uptrend = pd.notna(last["SMA50"]) and last["Close"] > last["SMA50"]
    downtrend = pd.notna(last["SMA50"]) and last["Close"] < last["SMA50"]
    near_ema21 = pd.notna(last["EMA21"]) and last["Close"] != 0 and abs(last["Close"] - last["EMA21"]) / last["Close"] < 0.02

    if uptrend and near_ema21 and 35 < last["RSI14"] < 55:
        score += 20
        reasons.append(("Healthy pullback to EMA21 within an uptrend", 20))
    if downtrend and near_ema21 and 45 < last["RSI14"] < 65:
        score -= 20
        reasons.append(("Pullback to EMA21 within a downtrend (continuation risk)", 20))

    return score, reasons


def score_mean_reversion(df: pd.DataFrame):
    if df is None or len(df) < 15:
        return 0.0, []
    last = df.iloc[-1]
    rsi = last["RSI14"]
    if rsi < 30:
        return 15.0, [(f"RSI {rsi:.0f} is oversold — mean-reversion bounce potential", 15)]
    if rsi > 70:
        return -15.0, [(f"RSI {rsi:.0f} is overbought — mean-reversion pullback risk", 15)]
    return 0.0, []


def score_multi_horizon(df: pd.DataFrame):
    """Daily-only replacement for the old intraday multi-timeframe model:
    checks whether short (price vs SMA20), medium (price vs SMA50), and
    long (price vs SMA200) horizons agree on direction."""
    if df is None or len(df) < 60:
        return 0.0, []
    last = df.iloc[-1]
    signals = []
    for col in ["SMA20", "SMA50", "SMA200"]:
        if pd.notna(last.get(col)):
            signals.append(1 if last["Close"] > last[col] else -1)

    if len(signals) < 2:
        return 0.0, []

    if all(s == 1 for s in signals):
        return 20.0, [("Short, medium & long-term horizons all bullish (price above SMA20/50/200)", 20)]
    if all(s == -1 for s in signals):
        return -20.0, [("Short, medium & long-term horizons all bearish (price below SMA20/50/200)", 20)]
    if len(set(signals)) > 1:
        return 0.0, [("Horizons disagree on direction — confidence reduced", 10)]
    return 0.0, []


def combine_scores(components: dict, enabled_models: dict = None):
    """
    components: {'trend': (score, reasons), 'breakout': (...), 'pullback': (...),
                 'reversion': (...), 'multi_horizon': (...)}
    enabled_models: {model_key: bool} — defaults to all-enabled if None.
    Returns: final_score (-100..100), confidence (0..100), label, sorted_reasons
    """
    if enabled_models is None:
        enabled_models = {k: True for k in MODEL_INFO}

    total = 0.0
    all_reasons = []
    active_scores = []

    for model_key, (score, reasons) in components.items():
        if not enabled_models.get(model_key, True):
            continue
        total += score
        active_scores.append(score)
        for text, weight in reasons:
            all_reasons.append((text, weight))

    base_score = float(max(-100.0, min(100.0, total)))

    signs = [1 if s > 5 else (-1 if s < -5 else 0) for s in active_scores]
    nonzero_signs = [s for s in signs if s != 0]
    if nonzero_signs:
        dominant = 1 if base_score >= 0 else -1
        agreement = nonzero_signs.count(dominant) / len(nonzero_signs)
    else:
        agreement = 0.0
    confidence = float(min(100.0, abs(base_score) * 0.7 + agreement * 30))

    if base_score > 25:
        label = "BUY"
    elif base_score < -25:
        label = "SELL"
    else:
        label = "HOLD"

    all_reasons.sort(key=lambda x: -x[1])
    return base_score, confidence, label, all_reasons


def score_all_models(daily_ind_df: pd.DataFrame) -> dict:
    """Runs every model against the daily indicator-enriched DataFrame.
    Returns {'trend': (score, reasons), ...} for all five models."""
    return {
        "trend": score_trend(daily_ind_df),
        "breakout": score_breakout(daily_ind_df),
        "pullback": score_pullback(daily_ind_df),
        "reversion": score_mean_reversion(daily_ind_df),
        "multi_horizon": score_multi_horizon(daily_ind_df),
    }
