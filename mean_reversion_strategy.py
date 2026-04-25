"""
Mean Reversion Strategy — live-trading adapter for strategy_core.py.

Exposes the same interface as strategy.py so trader.py needs no changes:
    analyse_symbol(symbol)           -> Optional[TradeSignal]
    should_exit_early(position, df)  -> bool
"""

import logging
from typing import Optional

import pandas as pd

import config
import mt5_client as mt5c
from strategy import TradeSignal
from strategy_core import align_timeframes, compute_indicators

log = logging.getLogger(__name__)


# ── parameter builder ─────────────────────────────────────────────────────────

def _params() -> dict:
    return {
        'ema_fast':        config.MR_EMA_FAST,
        'ema_slow':        config.MR_EMA_SLOW,
        'bb_period':       config.MR_BB_PERIOD,
        'bb_std':          config.MR_BB_STD,
        'rsi_period':      config.MR_RSI_PERIOD,
        'atr_period':      config.MR_ATR_PERIOD,
        'atr_sl_mult':     config.SL_ATR_MULT,
        'rr_ratio':        config.TP_ATR_MULT / config.SL_ATR_MULT,
        'rsi_oversold':    config.RSI_OVERSOLD,
        'rsi_overbought':  config.RSI_OVERBOUGHT,
        'atr_min_filter':  config.MR_ATR_MIN_FILTER,
    }


# ── signal generation ─────────────────────────────────────────────────────────

def analyse_symbol(symbol: str) -> Optional[TradeSignal]:
    """
    Fetch TREND_TF (H1) + SIGNAL_TF (M15) bars, run align_timeframes(),
    and convert the last-bar signal into a TradeSignal.
    """
    df_trend  = mt5c.get_bars(symbol, config.TREND_TF,  n=300)
    df_signal = mt5c.get_bars(symbol, config.SIGNAL_TF, n=300)

    if df_trend is None or df_signal is None:
        log.warning("MR: missing bars for %s — skip", symbol)
        return None

    p  = _params()
    df = align_timeframes(df_trend, df_signal, p)

    # Use second-to-last row: last closed bar (iloc[-1] is still forming)
    last = df.iloc[-2]

    if last['signal'] == 0 or pd.isna(last['atr']) or last['atr'] <= 0:
        return None

    direction = "buy" if last['signal'] == 1 else "sell"

    sl = last['sl_long']  if direction == "buy"  else last['sl_short']
    tp = last['tp_long']  if direction == "buy"  else last['tp_short']

    if pd.isna(sl) or pd.isna(tp):
        return None

    # Get live entry price from current tick
    tick = mt5c.get_tick(symbol)
    if tick is None:
        return None
    entry = tick["ask"] if direction == "buy" else tick["bid"]

    si = mt5c.get_symbol_info(symbol)
    digits = si["digits"] if si else 5

    sl = round(sl, digits)
    tp = round(tp, digits)

    trend_label = "bull" if last.get("h4_trend", last["trend"]) == 1 else "bear"
    reasons = [
        f"MR BB {'lower' if direction == 'buy' else 'upper'} band touch",
        f"RSI={last['rsi']:.1f}  trend={trend_label}",
        f"ATR={last['atr']:.5f}",
    ]

    signal = TradeSignal(
        symbol    = symbol,
        direction = direction,
        entry     = entry,
        sl        = sl,
        tp        = tp,
        atr       = float(last['atr']),
        reasons   = reasons,
    )

    log.info(
        "MR SIGNAL %s %s | entry=%.5f SL=%.5f TP=%.5f RR=%.2f | %s",
        symbol, direction.upper(), entry, sl, tp, signal.rr,
        ", ".join(reasons),
    )
    return signal


# ── early exit ────────────────────────────────────────────────────────────────

def should_exit_early(position: dict, signal_df: pd.DataFrame) -> bool:
    """
    Mean-reversion specific exit:
      BUY  → exit when price crosses ABOVE bb_mid (mean reached) OR trend flips bearish
      SELL → exit when price crosses BELOW bb_mid (mean reached) OR trend flips bullish

    signal_df is the raw M15 OHLCV bar data; we compute indicators here.
    """
    if len(signal_df) < 3:
        return False

    df   = compute_indicators(signal_df, _params())
    cur  = df.iloc[-2]   # last closed bar
    prev = df.iloc[-3]

    symbol    = position["symbol"]
    direction = position["type"]

    if direction == "buy":
        # Price reverted to mean
        mean_reached = (prev["close"] < prev["bb_mid"]) and (cur["close"] >= cur["bb_mid"])
        # Trend flipped — trade now going against us
        trend_flip   = cur["trend"] == -1
        if mean_reached:
            log.info("MR early exit BUY %s — price reached BB midline", symbol)
            return True
        if trend_flip:
            log.info("MR early exit BUY %s — trend flipped bearish", symbol)
            return True

    else:  # sell
        mean_reached = (prev["close"] > prev["bb_mid"]) and (cur["close"] <= cur["bb_mid"])
        trend_flip   = cur["trend"] == 1
        if mean_reached:
            log.info("MR early exit SELL %s — price reached BB midline", symbol)
            return True
        if trend_flip:
            log.info("MR early exit SELL %s — trend flipped bullish", symbol)
            return True

    return False
