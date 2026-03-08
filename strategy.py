"""
Strategy Engine — analyses each symbol and returns a trade signal.

Signal generation logic (all conditions must align):
─────────────────────────────────────────────────────
BUY signal:
  Trend  : close > EMA_fast > EMA_slow  (on TREND_TF)
           ADX > ADX_MIN  (trending, not ranging)
  Range  : Not in a BB squeeze on RANGE_TF (avoid choppy consolidation)
  Entry  : RSI oversold recovery (was < OVERSOLD, now crossing up)
           MACD histogram turning positive (hist[-1] > 0, hist[-2] <= 0)
           Stochastic %K < OS zone and %K crossing above %D
  Candle : Bullish candle-pattern confirmation (optional)

SELL signal (mirror image):
  Trend  : close < EMA_fast < EMA_slow
           ADX > ADX_MIN
  Range  : Not in BB squeeze
  Entry  : RSI overbought decay
           MACD histogram turning negative
           Stochastic %K > OB zone and %K crossing below %D
  Candle : Bearish candle-pattern confirmation (optional)

Returns a TradeSignal dataclass or None.
"""

from dataclasses import dataclass, field
from typing import Optional
import logging

import pandas as pd

import config
import indicators as ind
import mt5_client as mt5c

log = logging.getLogger(__name__)


# ── signal dataclass ──────────────────────────────────────────────────────────

@dataclass
class TradeSignal:
    symbol:    str
    direction: str        # "buy" | "sell"
    entry:     float
    sl:        float
    tp:        float
    atr:       float
    reasons:   list[str] = field(default_factory=list)

    @property
    def sl_distance(self) -> float:
        return abs(self.entry - self.sl)

    @property
    def rr(self) -> float:
        risk   = abs(self.entry - self.sl)
        reward = abs(self.tp - self.entry)
        return reward / risk if risk else 0


# ── market-state helpers ──────────────────────────────────────────────────────

def _is_trending(row: pd.Series, direction: str) -> tuple[bool, list[str]]:
    """Check trend conditions on the TREND_TF row."""
    reasons = []
    if direction == "buy":
        ok_ema = row["ema_fast"] > row["ema_slow"] and row["close"] > row["ema_fast"]
        if ok_ema:
            reasons.append("EMA bullish stack")
    else:
        ok_ema = row["ema_fast"] < row["ema_slow"] and row["close"] < row["ema_fast"]
        if ok_ema:
            reasons.append("EMA bearish stack")

    ok_adx = row["adx"] > config.ADX_MIN
    if ok_adx:
        reasons.append(f"ADX {row['adx']:.1f}")

    return ok_ema and ok_adx, reasons


def _is_ranging(row: pd.Series) -> bool:
    """True if BB squeeze detected (avoid choppy range)."""
    return row["bb_squeeze"] < config.BB_SQUEEZE_RATIO


def _entry_conditions(
    df: pd.DataFrame,
    direction: str,
) -> tuple[bool, list[str]]:
    """
    Check entry conditions on SIGNAL_TF (last two closed candles).
    Returns (all_ok, reasons_list).
    """
    cur  = df.iloc[-1]
    prev = df.iloc[-2]
    reasons = []

    if direction == "buy":
        # RSI: was oversold, now recovering
        rsi_ok = prev["rsi"] < config.RSI_OVERSOLD and cur["rsi"] > prev["rsi"]
        if rsi_ok:
            reasons.append(f"RSI recovery {cur['rsi']:.1f}")

        # MACD histogram cross positive
        macd_ok = cur["macd_hist"] > 0 and prev["macd_hist"] <= 0
        if macd_ok:
            reasons.append("MACD hist bullish cross")

        # Stochastic: oversold + %K crossing above %D
        stoch_ok = (
            cur["stoch_k"] < config.STOCH_OS
            and cur["stoch_k"] > cur["stoch_d"]
            and prev["stoch_k"] <= prev["stoch_d"]
        )
        if stoch_ok:
            reasons.append(f"Stoch OS cross {cur['stoch_k']:.1f}")

        # Need at least 2 of 3 entry signals
        score = int(rsi_ok) + int(macd_ok) + int(stoch_ok)

        # Optional candle confirmation
        candle_ok = True
        if config.USE_CANDLE_CONFIRM:
            bull_eng = ind.is_bullish_engulfing(df).iloc[-1]
            hammer   = ind.is_hammer(df).iloc[-1]
            candle_ok = bull_eng or hammer
            if candle_ok:
                reasons.append("Candle confirm")

        return score >= 2 and candle_ok, reasons

    else:  # sell
        rsi_ok = prev["rsi"] > config.RSI_OVERBOUGHT and cur["rsi"] < prev["rsi"]
        if rsi_ok:
            reasons.append(f"RSI decay {cur['rsi']:.1f}")

        macd_ok = cur["macd_hist"] < 0 and prev["macd_hist"] >= 0
        if macd_ok:
            reasons.append("MACD hist bearish cross")

        stoch_ok = (
            cur["stoch_k"] > config.STOCH_OB
            and cur["stoch_k"] < cur["stoch_d"]
            and prev["stoch_k"] >= prev["stoch_d"]
        )
        if stoch_ok:
            reasons.append(f"Stoch OB cross {cur['stoch_k']:.1f}")

        score = int(rsi_ok) + int(macd_ok) + int(stoch_ok)

        candle_ok = True
        if config.USE_CANDLE_CONFIRM:
            bear_eng = ind.is_bearish_engulfing(df).iloc[-1]
            star     = ind.is_shooting_star(df).iloc[-1]
            candle_ok = bear_eng or star
            if candle_ok:
                reasons.append("Candle confirm")

        return score >= 2 and candle_ok, reasons


# ── SL / TP calculation ───────────────────────────────────────────────────────

def _calc_sl_tp(
    entry: float,
    atr: float,
    direction: str,
    digits: int,
) -> tuple[float, float]:
    sl_dist = atr * config.SL_ATR_MULT
    tp_dist = atr * config.TP_ATR_MULT
    if direction == "buy":
        sl = round(entry - sl_dist, digits)
        tp = round(entry + tp_dist, digits)
    else:
        sl = round(entry + sl_dist, digits)
        tp = round(entry - tp_dist, digits)
    return sl, tp


# ── main analyser ─────────────────────────────────────────────────────────────

def analyse_symbol(symbol: str) -> Optional[TradeSignal]:
    """
    Fetch multi-timeframe data, apply indicators, run signal logic.
    Returns a TradeSignal or None.
    """
    # Fetch bars for each timeframe
    trend_bars  = mt5c.get_bars(symbol, config.TREND_TF,  n=200)
    signal_bars = mt5c.get_bars(symbol, config.SIGNAL_TF, n=200)
    range_bars  = mt5c.get_bars(symbol, config.RANGE_TF,  n=100)

    if trend_bars is None or signal_bars is None or range_bars is None:
        log.warning("Missing bars for %s — skip", symbol)
        return None

    # Compute indicators on each timeframe
    trend_ind  = ind.compute_all(trend_bars)
    signal_ind = ind.compute_all(signal_bars)
    range_ind  = ind.compute_all(range_bars)

    # Use last closed candle rows (iloc[-2] = last closed, -1 = forming)
    trend_row  = trend_ind.iloc[-2]
    range_row  = range_ind.iloc[-2]
    signal_cur = signal_ind.iloc[-2]

    # Current ATR for SL/TP
    atr_val = float(signal_cur["atr"])
    if atr_val <= 0:
        return None

    # Symbol precision
    si = mt5c.get_symbol_info(symbol)
    if si is None:
        return None
    digits = si["digits"]

    # Entry price (mid of last closed signal bar)
    tick  = mt5c.get_tick(symbol)
    if tick is None:
        return None

    # Check both directions
    for direction in ("buy", "sell"):
        # 1. Trend filter (H1)
        trend_ok, trend_reasons = _is_trending(trend_row, direction)
        if not trend_ok:
            continue

        # 2. Range filter (H4) — skip if in squeeze
        if _is_ranging(range_row):
            log.debug("%s %s: BB squeeze on %s — skip", symbol, direction, config.RANGE_TF)
            continue

        # 3. Entry signals (M15)
        entry_ok, entry_reasons = _entry_conditions(signal_ind, direction)
        if not entry_ok:
            continue

        # 4. Build SL/TP
        entry = tick["ask"] if direction == "buy" else tick["bid"]
        sl, tp = _calc_sl_tp(entry, atr_val, direction, digits)

        signal = TradeSignal(
            symbol    = symbol,
            direction = direction,
            entry     = entry,
            sl        = sl,
            tp        = tp,
            atr       = atr_val,
            reasons   = trend_reasons + entry_reasons,
        )

        log.info(
            "SIGNAL %s %s | entry=%.5f SL=%.5f TP=%.5f RR=%.2f | %s",
            symbol, direction.upper(), entry, sl, tp, signal.rr,
            ", ".join(signal.reasons),
        )
        return signal   # return first valid signal found

    return None


# ── exit analysis ─────────────────────────────────────────────────────────────

def should_exit_early(position: dict, signal_df: pd.DataFrame) -> bool:
    """
    Detect early-exit conditions for an existing position
    (trend reversal or momentum exhaustion).
    Returns True if we should close the trade NOW.
    """
    df  = ind.compute_all(signal_df)
    cur = df.iloc[-2]
    direction = position["type"]

    if direction == "buy":
        # Exit if: EMA cross against us OR RSI overbought exhaustion + MACD turning down
        ema_cross_down  = cur["ema_fast"] < cur["ema_slow"]
        macd_exhausted  = cur["macd_hist"] < 0 and df.iloc[-3]["macd_hist"] >= 0
        rsi_ob          = cur["rsi"] > config.RSI_OVERBOUGHT
        if ema_cross_down:
            log.info("Early exit BUY %s — EMA bearish cross", position["symbol"])
            return True
        if rsi_ob and macd_exhausted:
            log.info("Early exit BUY %s — RSI OB + MACD turning down", position["symbol"])
            return True

    else:  # sell
        ema_cross_up    = cur["ema_fast"] > cur["ema_slow"]
        macd_exhausted  = cur["macd_hist"] > 0 and df.iloc[-3]["macd_hist"] <= 0
        rsi_os          = cur["rsi"] < config.RSI_OVERSOLD
        if ema_cross_up:
            log.info("Early exit SELL %s — EMA bullish cross", position["symbol"])
            return True
        if rsi_os and macd_exhausted:
            log.info("Early exit SELL %s — RSI OS + MACD turning up", position["symbol"])
            return True

    return False
