"""
MT5 Client — connection, data fetching, and order execution.
"""

import logging
import time
from datetime import datetime
from typing import Optional

import MetaTrader5 as mt5
import pandas as pd

import config

log = logging.getLogger(__name__)

# ── timeframe map ─────────────────────────────────────────────────────────────
TF_MAP = {
    "M1":  mt5.TIMEFRAME_M1,
    "M5":  mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1":  mt5.TIMEFRAME_H1,
    "H4":  mt5.TIMEFRAME_H4,
    "D1":  mt5.TIMEFRAME_D1,
    "W1":  mt5.TIMEFRAME_W1,
}


# ── connection ────────────────────────────────────────────────────────────────

def connect() -> bool:
    """Initialise and log in to MT5. Returns True on success."""
    kwargs = {}
    if config.MT5_PATH:
        kwargs["path"] = config.MT5_PATH

    if not mt5.initialize(**kwargs):
        log.error("MT5 initialize() failed: %s", mt5.last_error())
        return False

    if config.MT5_LOGIN:
        ok = mt5.login(
            login=config.MT5_LOGIN,
            password=config.MT5_PASSWORD,
            server=config.MT5_SERVER,
        )
        if not ok:
            log.error("MT5 login failed: %s", mt5.last_error())
            mt5.shutdown()
            return False

    info = mt5.account_info()
    if info is None:
        log.error("Cannot read account info: %s", mt5.last_error())
        mt5.shutdown()
        return False

    log.info(
        "Connected — account=%s  server=%s  balance=%.2f  leverage=1:%s",
        info.login, info.server, info.balance, info.leverage,
    )
    return True


def disconnect():
    mt5.shutdown()
    log.info("MT5 disconnected.")


# ── account ───────────────────────────────────────────────────────────────────

def get_account() -> dict:
    """Return a dict with key account fields."""
    info = mt5.account_info()
    if info is None:
        return {}
    return {
        "balance":    info.balance,
        "equity":     info.equity,
        "margin":     info.margin,
        "free_margin": info.margin_free,
        "leverage":   info.leverage,
        "currency":   info.currency,
    }


# ── market data ───────────────────────────────────────────────────────────────

def get_bars(symbol: str, timeframe: str, n: int = 300) -> Optional[pd.DataFrame]:
    """
    Fetch the last *n* closed bars for *symbol* on *timeframe*.
    Returns a DataFrame with columns: time, open, high, low, close, volume.
    """
    tf = TF_MAP.get(timeframe)
    if tf is None:
        log.error("Unknown timeframe: %s", timeframe)
        return None

    rates = mt5.copy_rates_from_pos(symbol, tf, 0, n)
    if rates is None or len(rates) == 0:
        log.warning("No data for %s %s: %s", symbol, timeframe, mt5.last_error())
        return None

    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    df.set_index("time", inplace=True)
    df = df[["open", "high", "low", "close", "tick_volume"]].rename(
        columns={"tick_volume": "volume"}
    )
    return df


def get_tick(symbol: str) -> Optional[dict]:
    """Return the latest bid/ask tick for a symbol."""
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return None
    return {"bid": tick.bid, "ask": tick.ask, "time": tick.time}


def get_symbol_info(symbol: str) -> Optional[dict]:
    """Return symbol properties needed for lot-size calculations."""
    si = mt5.symbol_info(symbol)
    if si is None:
        log.warning("symbol_info None for %s", symbol)
        return None
    return {
        "digits":         si.digits,
        "point":          si.point,
        "contract_size":  si.trade_contract_size,
        "volume_min":     si.volume_min,
        "volume_max":     si.volume_max,
        "volume_step":    si.volume_step,
        "tick_value":     si.trade_tick_value,
        "tick_size":      si.trade_tick_size,
    }


# ── positions ─────────────────────────────────────────────────────────────────

def get_open_positions(symbol: str = None) -> list[dict]:
    """
    Return list of open positions. Optionally filter by symbol.
    Each entry: symbol, ticket, type ('buy'|'sell'), volume, open_price,
                sl, tp, profit, magic.
    """
    positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
    if not positions:
        return []

    result = []
    for p in positions:
        if p.magic != config.MAGIC_NUMBER:
            continue
        result.append({
            "ticket":     p.ticket,
            "symbol":     p.symbol,
            "type":       "buy" if p.type == mt5.ORDER_TYPE_BUY else "sell",
            "volume":     p.volume,
            "open_price": p.price_open,
            "sl":         p.sl,
            "tp":         p.tp,
            "profit":     p.profit,
            "magic":      p.magic,
        })
    return result


# ── order execution ───────────────────────────────────────────────────────────

def _send_order(request: dict) -> Optional[dict]:
    """Send an order to MT5 with retries. Returns result dict or None."""
    for attempt in range(1, config.MAX_RETRIES + 1):
        result = mt5.order_send(request)
        if result is None:
            log.error("order_send returned None: %s", mt5.last_error())
            time.sleep(1)
            continue
        if result.retcode == mt5.TRADE_RETCODE_DONE:
            return {"ticket": result.order, "retcode": result.retcode}
        # Requote / price changed — retry with fresh tick
        if result.retcode in (mt5.TRADE_RETCODE_REQUOTE,
                               mt5.TRADE_RETCODE_PRICE_CHANGED,
                               mt5.TRADE_RETCODE_PRICE_OFF):
            log.warning("Requote on attempt %d, retrying...", attempt)
            time.sleep(0.5)
            continue
        log.error("Order failed (retcode=%s): %s", result.retcode, result.comment)
        return None
    return None


def open_trade(
    symbol: str,
    direction: str,      # "buy" | "sell"
    volume: float,
    sl: float,
    tp: float,
    comment: str = "AlgoTrader",
    magic: int = None,
) -> Optional[dict]:
    """Open a market order. Returns result dict on success."""
    tick = get_tick(symbol)
    if tick is None:
        log.error("Cannot get tick for %s", symbol)
        return None

    order_type = mt5.ORDER_TYPE_BUY if direction == "buy" else mt5.ORDER_TYPE_SELL
    price      = tick["ask"] if direction == "buy" else tick["bid"]

    effective_magic = magic if magic is not None else config.MAGIC_NUMBER
    request = {
        "action":    mt5.TRADE_ACTION_DEAL,
        "symbol":    symbol,
        "volume":    volume,
        "type":      order_type,
        "price":     price,
        "sl":        sl,
        "tp":        tp,
        "deviation": config.DEVIATION,
        "magic":     effective_magic,
        "comment":   comment,
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    log.info("Opening %s %s vol=%.2f sl=%.5f tp=%.5f magic=%d",
             direction.upper(), symbol, volume, sl, tp, effective_magic)
    return _send_order(request)


def close_trade(position: dict) -> bool:
    """Close an open position by ticket."""
    symbol    = position["symbol"]
    ticket    = position["ticket"]
    volume    = position["volume"]
    pos_type  = position["type"]

    tick = get_tick(symbol)
    if tick is None:
        return False

    close_type  = mt5.ORDER_TYPE_SELL if pos_type == "buy" else mt5.ORDER_TYPE_BUY
    close_price = tick["bid"]         if pos_type == "buy" else tick["ask"]

    request = {
        "action":    mt5.TRADE_ACTION_DEAL,
        "symbol":    symbol,
        "volume":    volume,
        "type":      close_type,
        "position":  ticket,
        "price":     close_price,
        "deviation": config.DEVIATION,
        "magic":     config.MAGIC_NUMBER,
        "comment":   "close",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }
    log.info("Closing %s ticket=%d", symbol, ticket)
    res = _send_order(request)
    return res is not None


def modify_sl(ticket: int, new_sl: float) -> bool:
    """Move the stop-loss of an open position."""
    request = {
        "action":   mt5.TRADE_ACTION_SLTP,
        "position": ticket,
        "sl":       new_sl,
    }
    result = mt5.order_send(request)
    if result and result.retcode == mt5.TRADE_RETCODE_DONE:
        log.debug("SL moved ticket=%d to %.5f", ticket, new_sl)
        return True
    log.warning("modify_sl failed ticket=%d: %s", ticket,
                 result.comment if result else mt5.last_error())
    return False
