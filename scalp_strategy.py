"""
Scalping Strategy Engine (M1/M5/M15)

Signal logic — all conditions must align:
──────────────────────────────────────────
BUY scalp:
  Trend (M5)  : close > EMA9 > EMA21  AND  ADX > 25
  Range (M15) : NOT in BB squeeze (avoid flat M15)
  Hour filter : within SCALP_ACTIVE_HOURS (avoid dead sessions)
  Entry (M1)  : Need ≥ 2 of:
    • RSI(7) < 30, now ticking up
    • MACD(5,13,4) histogram turning positive
    • Stoch(3,2,2) %K < 20 and crossing above %D
  Price near BB lower (M1) — buying dips inside structure

SELL scalp (mirror):
  Trend (M5)  : close < EMA9 < EMA21  AND  ADX > 25
  Range (M15) : NOT in BB squeeze
  Entry (M1)  : ≥ 2 of RSI OB / MACD hist negative cross / Stoch OB cross
  Price near BB upper (M1)

Candle patterns disabled for scalping (too slow on M1).
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
import logging

import pandas as pd

import config
import indicators as ind
import mt5_client as mt5c

log = logging.getLogger(__name__)


# ── fast indicator helpers (uses scalp-specific periods) ─────────────────────

def _scalp_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Compute scalp-tuned indicators on a DataFrame."""
    out = df.copy()

    # EMA
    out["ema_fast"] = df["close"].ewm(span=config.SCALP_EMA_FAST, adjust=False).mean()
    out["ema_slow"] = df["close"].ewm(span=config.SCALP_EMA_SLOW, adjust=False).mean()

    # ATR (Wilder)
    h, l, pc = df["high"], df["low"], df["close"].shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    out["atr"] = tr.ewm(alpha=1 / config.SCALP_ATR_PERIOD, adjust=False).mean()

    # RSI
    delta = df["close"].diff()
    gain  = delta.clip(lower=0)
    loss  = (-delta).clip(lower=0)
    rs    = (gain.ewm(alpha=1/config.SCALP_RSI_PERIOD, adjust=False).mean() /
             loss.ewm(alpha=1/config.SCALP_RSI_PERIOD, adjust=False).mean())
    out["rsi"] = 100 - 100 / (1 + rs)

    # MACD
    fast_e = df["close"].ewm(span=config.SCALP_MACD_FAST,   adjust=False).mean()
    slow_e = df["close"].ewm(span=config.SCALP_MACD_SLOW,   adjust=False).mean()
    macd_l = fast_e - slow_e
    sig_l  = macd_l.ewm(span=config.SCALP_MACD_SIGNAL, adjust=False).mean()
    out["macd"]        = macd_l
    out["macd_signal"] = sig_l
    out["macd_hist"]   = macd_l - sig_l

    # Stochastic
    low_min  = df["low"].rolling(config.SCALP_STOCH_K).min()
    high_max = df["high"].rolling(config.SCALP_STOCH_K).max()
    import numpy as np
    fast_k = 100 * (df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)
    slow_k = fast_k.rolling(config.SCALP_STOCH_SLOW).mean()
    slow_d = slow_k.rolling(config.SCALP_STOCH_D).mean()
    out["stoch_k"] = slow_k
    out["stoch_d"] = slow_d

    # ADX (Wilder)
    plus_dm  = (df["high"] - df["high"].shift(1)).clip(lower=0).where(
        (df["high"] - df["high"].shift(1)) > (df["low"].shift(1) - df["low"]), 0)
    minus_dm = (df["low"].shift(1) - df["low"]).clip(lower=0).where(
        (df["low"].shift(1) - df["low"]) > (df["high"] - df["high"].shift(1)), 0)
    atr_w    = tr.ewm(alpha=1 / config.SCALP_ADX_PERIOD, adjust=False).mean()
    plus_di  = 100 * plus_dm.ewm( alpha=1/config.SCALP_ADX_PERIOD, adjust=False).mean() / atr_w.replace(0, 1e-9)
    minus_di = 100 * minus_dm.ewm(alpha=1/config.SCALP_ADX_PERIOD, adjust=False).mean() / atr_w.replace(0, 1e-9)
    dx       = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, 1e-9)
    out["adx"]      = dx.ewm(alpha=1/config.SCALP_ADX_PERIOD, adjust=False).mean()
    out["plus_di"]  = plus_di
    out["minus_di"] = minus_di

    # Bollinger Bands
    mid   = df["close"].rolling(config.SCALP_BB_PERIOD).mean()
    sigma = df["close"].rolling(config.SCALP_BB_PERIOD).std()
    out["bb_upper"]   = mid + config.SCALP_BB_STD * sigma
    out["bb_mid"]     = mid
    out["bb_lower"]   = mid - config.SCALP_BB_STD * sigma
    out["bb_width"]   = out["bb_upper"] - out["bb_lower"]
    out["bb_squeeze"] = out["bb_width"] / out["atr"].replace(0, 1e-9)

    return out


# ── signal dataclass ──────────────────────────────────────────────────────────

@dataclass
class ScalpSignal:
    symbol:    str
    direction: str   # "buy" | "sell"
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


# ── helpers ───────────────────────────────────────────────────────────────────

def _active_session() -> bool:
    """Return True if the current UTC hour is in SCALP_ACTIVE_HOURS."""
    hour = datetime.now(timezone.utc).hour
    return hour in config.SCALP_ACTIVE_HOURS


def _trend_ok(row: pd.Series, direction: str) -> tuple[bool, list[str]]:
    reasons = []
    if direction == "buy":
        ok_ema = row["ema_fast"] > row["ema_slow"] and row["close"] > row["ema_fast"]
        if ok_ema:
            reasons.append(f"M5 EMA bull stack")
    else:
        ok_ema = row["ema_fast"] < row["ema_slow"] and row["close"] < row["ema_fast"]
        if ok_ema:
            reasons.append(f"M5 EMA bear stack")

    ok_adx = row["adx"] > config.SCALP_ADX_MIN
    if ok_adx:
        reasons.append(f"ADX {row['adx']:.1f}")

    return ok_ema and ok_adx, reasons


def _entry_signals(df: pd.DataFrame, direction: str) -> tuple[bool, list[str]]:
    """Check M1 entry conditions. Need ≥ 2 of 3 sub-signals."""
    cur  = df.iloc[-1]
    prev = df.iloc[-2]
    reasons = []

    if direction == "buy":
        rsi_ok = (prev["rsi"] < config.SCALP_RSI_OVERSOLD
                  and cur["rsi"] > prev["rsi"])
        if rsi_ok:
            reasons.append(f"RSI(7) recovery {cur['rsi']:.1f}")

        macd_ok = cur["macd_hist"] > 0 and prev["macd_hist"] <= 0
        if macd_ok:
            reasons.append("MACD hist +cross")

        stoch_ok = (cur["stoch_k"] < config.SCALP_STOCH_OS
                    and cur["stoch_k"] > cur["stoch_d"]
                    and prev["stoch_k"] <= prev["stoch_d"])
        if stoch_ok:
            reasons.append(f"Stoch OS cross {cur['stoch_k']:.1f}")

        # Price near BB lower (buying a dip)
        bb_ok = cur["close"] < cur["bb_mid"]
        if bb_ok:
            reasons.append("Near BB lower")

    else:  # sell
        rsi_ok = (prev["rsi"] > config.SCALP_RSI_OVERBOUGHT
                  and cur["rsi"] < prev["rsi"])
        if rsi_ok:
            reasons.append(f"RSI(7) decay {cur['rsi']:.1f}")

        macd_ok = cur["macd_hist"] < 0 and prev["macd_hist"] >= 0
        if macd_ok:
            reasons.append("MACD hist -cross")

        stoch_ok = (cur["stoch_k"] > config.SCALP_STOCH_OB
                    and cur["stoch_k"] < cur["stoch_d"]
                    and prev["stoch_k"] >= prev["stoch_d"])
        if stoch_ok:
            reasons.append(f"Stoch OB cross {cur['stoch_k']:.1f}")

        bb_ok = cur["close"] > cur["bb_mid"]
        if bb_ok:
            reasons.append("Near BB upper")

    # Count core signals (first 3, excluding BB)
    core = [rsi_ok, macd_ok, stoch_ok]
    return sum(core) >= 2, reasons


def _calc_sl_tp(entry: float, atr: float, direction: str, digits: int) -> tuple[float, float]:
    sl_dist = atr * config.SCALP_SL_ATR_MULT
    tp_dist = atr * config.SCALP_TP_ATR_MULT
    if direction == "buy":
        return round(entry - sl_dist, digits), round(entry + tp_dist, digits)
    return round(entry + sl_dist, digits), round(entry - tp_dist, digits)


# ── main analyser ─────────────────────────────────────────────────────────────

def analyse_symbol(symbol: str) -> Optional[ScalpSignal]:
    """
    Fetch M1/M5/M15 data, apply scalp indicators, return signal or None.
    """
    if not _active_session():
        return None

    trend_bars  = mt5c.get_bars(symbol, config.SCALP_TREND_TF,  n=100)
    signal_bars = mt5c.get_bars(symbol, config.SCALP_SIGNAL_TF, n=100)
    range_bars  = mt5c.get_bars(symbol, config.SCALP_RANGE_TF,  n=60)

    if trend_bars is None or signal_bars is None or range_bars is None:
        return None

    trend_ind  = _scalp_indicators(trend_bars)
    signal_ind = _scalp_indicators(signal_bars)
    range_ind  = _scalp_indicators(range_bars)

    trend_row  = trend_ind.iloc[-2]
    range_row  = range_ind.iloc[-2]

    atr_val = float(signal_ind.iloc[-2]["atr"])
    if atr_val <= 0:
        return None

    si = mt5c.get_symbol_info(symbol)
    if si is None:
        return None
    digits = si["digits"]

    tick = mt5c.get_tick(symbol)
    if tick is None:
        return None

    # BB squeeze on M15 → skip
    if range_row["bb_squeeze"] < config.SCALP_BB_SQUEEZE_RATIO:
        log.debug("%s: M15 BB squeeze — skip scalp", symbol)
        return None

    for direction in ("buy", "sell"):
        trend_ok, trend_reasons = _trend_ok(trend_row, direction)
        if not trend_ok:
            continue

        entry_ok, entry_reasons = _entry_signals(signal_ind, direction)
        if not entry_ok:
            continue

        entry = tick["ask"] if direction == "buy" else tick["bid"]
        sl, tp = _calc_sl_tp(entry, atr_val, direction, digits)

        sig = ScalpSignal(
            symbol    = symbol,
            direction = direction,
            entry     = entry,
            sl        = sl,
            tp        = tp,
            atr       = atr_val,
            reasons   = trend_reasons + entry_reasons,
        )
        log.info(
            "SCALP SIGNAL %s %s | entry=%.5f SL=%.5f TP=%.5f RR=%.2f | %s",
            symbol, direction.upper(), entry, sl, tp, sig.rr,
            ", ".join(sig.reasons),
        )
        return sig

    return None


# ── early exit for scalp positions ───────────────────────────────────────────

def should_exit_early(position: dict, signal_df: pd.DataFrame) -> bool:
    """
    Quick exit for scalp positions — react to M1 momentum flip.
    Much more sensitive than swing exit.
    """
    df  = _scalp_indicators(signal_df)
    cur = df.iloc[-1]
    direction = position["type"]

    if direction == "buy":
        # Exit if M1 EMA flips OR RSI > OB while MACD hist turns negative
        if cur["ema_fast"] < cur["ema_slow"]:
            log.info("Scalp early exit BUY %s — M1 EMA cross down", position["symbol"])
            return True
        if cur["rsi"] > config.SCALP_RSI_OVERBOUGHT and cur["macd_hist"] < 0:
            log.info("Scalp early exit BUY %s — RSI OB + MACD negative", position["symbol"])
            return True
    else:
        if cur["ema_fast"] > cur["ema_slow"]:
            log.info("Scalp early exit SELL %s — M1 EMA cross up", position["symbol"])
            return True
        if cur["rsi"] < config.SCALP_RSI_OVERSOLD and cur["macd_hist"] > 0:
            log.info("Scalp early exit SELL %s — RSI OS + MACD positive", position["symbol"])
            return True

    return False
