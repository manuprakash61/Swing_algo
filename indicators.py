"""
Technical indicators — all computed on a pandas DataFrame with
columns: open, high, low, close, volume.
"""

import numpy as np
import pandas as pd

import config


# ── helpers ───────────────────────────────────────────────────────────────────

def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def _rma(series: pd.Series, period: int) -> pd.Series:
    """Wilder's smoothing (RMA) — used by RSI and ATR."""
    return series.ewm(alpha=1 / period, adjust=False).mean()


# ── individual indicators ─────────────────────────────────────────────────────

def ema(df: pd.DataFrame, period: int, col: str = "close") -> pd.Series:
    return _ema(df[col], period)


def atr(df: pd.DataFrame, period: int = config.ATR_PERIOD) -> pd.Series:
    h, l, pc = df["high"], df["low"], df["close"].shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return _rma(tr, period)


def rsi(df: pd.DataFrame, period: int = config.RSI_PERIOD) -> pd.Series:
    delta = df["close"].diff()
    gain  = delta.clip(lower=0)
    loss  = (-delta).clip(lower=0)
    rs    = _rma(gain, period) / _rma(loss, period).replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def macd(
    df: pd.DataFrame,
    fast: int   = config.MACD_FAST,
    slow: int   = config.MACD_SLOW,
    signal: int = config.MACD_SIGNAL,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Returns (macd_line, signal_line, histogram)."""
    fast_ema   = _ema(df["close"], fast)
    slow_ema   = _ema(df["close"], slow)
    macd_line  = fast_ema - slow_ema
    signal_line = _ema(macd_line, signal)
    hist       = macd_line - signal_line
    return macd_line, signal_line, hist


def stochastic(
    df: pd.DataFrame,
    k_period: int   = config.STOCH_K,
    d_period: int   = config.STOCH_D,
    slow_period:int = config.STOCH_SLOW,
) -> tuple[pd.Series, pd.Series]:
    """Returns (%K, %D) slow stochastic."""
    low_min  = df["low"].rolling(k_period).min()
    high_max = df["high"].rolling(k_period).max()
    fast_k   = 100 * (df["close"] - low_min) / (high_max - low_min).replace(0, np.nan)
    slow_k   = fast_k.rolling(slow_period).mean()
    slow_d   = slow_k.rolling(d_period).mean()
    return slow_k, slow_d


def adx(df: pd.DataFrame, period: int = config.ADX_PERIOD) -> pd.Series:
    """Average Directional Index."""
    h, l, pc = df["high"], df["low"], df["close"].shift(1)
    tr   = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    plus_dm  = (h - h.shift(1)).clip(lower=0).where((h - h.shift(1)) > (l.shift(1) - l), 0)
    minus_dm = (l.shift(1) - l).clip(lower=0).where((l.shift(1) - l) > (h - h.shift(1)), 0)

    atr_w     = _rma(tr,       period)
    plus_di   = 100 * _rma(plus_dm,  period) / atr_w.replace(0, np.nan)
    minus_di  = 100 * _rma(minus_dm, period) / atr_w.replace(0, np.nan)
    dx        = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return _rma(dx, period), plus_di, minus_di


def bollinger_bands(
    df: pd.DataFrame,
    period: int = config.BB_PERIOD,
    std:    float = config.BB_STD,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Returns (upper, middle, lower) Bollinger Bands."""
    mid   = df["close"].rolling(period).mean()
    sigma = df["close"].rolling(period).std()
    return mid + std * sigma, mid, mid - std * sigma


# ── composite: all indicators in one call ─────────────────────────────────────

def compute_all(df: pd.DataFrame) -> pd.DataFrame:
    """
    Append all indicator columns to *df* and return the result.
    Columns added (suffix _N where N = period if needed):
        ema_fast, ema_slow, atr, rsi,
        macd, macd_signal, macd_hist,
        stoch_k, stoch_d,
        adx, plus_di, minus_di,
        bb_upper, bb_mid, bb_lower, bb_width, bb_squeeze
    """
    out = df.copy()

    out["ema_fast"]  = ema(df, config.EMA_FAST)
    out["ema_slow"]  = ema(df, config.EMA_SLOW)
    out["atr"]       = atr(df)

    out["rsi"] = rsi(df)

    ml, sl, mh = macd(df)
    out["macd"]        = ml
    out["macd_signal"] = sl
    out["macd_hist"]   = mh

    sk, sd = stochastic(df)
    out["stoch_k"] = sk
    out["stoch_d"] = sd

    adx_val, plus_di_val, minus_di_val = adx(df)
    out["adx"]      = adx_val
    out["plus_di"]  = plus_di_val
    out["minus_di"] = minus_di_val

    bb_upper, bb_mid, bb_lower = bollinger_bands(df)
    out["bb_upper"]   = bb_upper
    out["bb_mid"]     = bb_mid
    out["bb_lower"]   = bb_lower
    out["bb_width"]   = bb_upper - bb_lower          # absolute BB width
    out["bb_squeeze"] = (bb_upper - bb_lower) / out["atr"]  # squeeze ratio

    return out


# ── candle pattern helpers ────────────────────────────────────────────────────

def is_bullish_engulfing(df: pd.DataFrame) -> pd.Series:
    """True on the bar where a bullish engulfing forms."""
    prev_bear = df["close"].shift(1) < df["open"].shift(1)
    curr_bull = df["close"] > df["open"]
    engulf    = (df["open"] < df["close"].shift(1)) & (df["close"] > df["open"].shift(1))
    return prev_bear & curr_bull & engulf


def is_bearish_engulfing(df: pd.DataFrame) -> pd.Series:
    prev_bull = df["close"].shift(1) > df["open"].shift(1)
    curr_bear = df["close"] < df["open"]
    engulf    = (df["open"] > df["close"].shift(1)) & (df["close"] < df["open"].shift(1))
    return prev_bull & curr_bear & engulf


def is_hammer(df: pd.DataFrame) -> pd.Series:
    """Hammer / pin bar — long lower wick, small body."""
    body  = (df["close"] - df["open"]).abs()
    lower = df[["open", "close"]].min(axis=1) - df["low"]
    upper = df["high"] - df[["open", "close"]].max(axis=1)
    return (lower > 2 * body) & (upper < body) & (body > 0)


def is_shooting_star(df: pd.DataFrame) -> pd.Series:
    body  = (df["close"] - df["open"]).abs()
    upper = df["high"] - df[["open", "close"]].max(axis=1)
    lower = df[["open", "close"]].min(axis=1) - df["low"]
    return (upper > 2 * body) & (lower < body) & (body > 0)
