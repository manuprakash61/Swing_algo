"""
Risk Manager — calculates lot sizes, validates trades against account rules,
and manages trailing stops.

All key limits are passed as arguments so swing and scalp can share this
module with their own config values.
"""

import logging
import math

import config
import mt5_client as mt5c

log = logging.getLogger(__name__)


# ── lot-size calculation ───────────────────────────────────────────────────────

def calculate_lot_size(
    symbol: str,
    sl_pips: float,      # stop-loss distance in price points (NOT pips)
    account: dict,
    risk_pct: float = None,  # override config.RISK_PERCENT when passed
) -> float:
    """
    Calculate position volume so that a stop-loss hit costs exactly
    risk_pct % of account balance.

    Formula:
        risk_amount   = balance * risk_pct / 100
        point_value   = tick_value / tick_size  ($ per lot per 1 point)
        lots          = risk_amount / (sl_pips * point_value)
    """
    si = mt5c.get_symbol_info(symbol)
    if si is None:
        return 0.01

    balance  = account.get("balance", 1000)
    pct      = risk_pct if risk_pct is not None else config.RISK_PERCENT
    risk_amount = balance * pct / 100.0

    tick_value  = si["tick_value"]
    tick_size   = si["tick_size"]
    point_value = tick_value / tick_size  # $ per lot per 1-point move

    if point_value <= 0 or sl_pips <= 0:
        log.warning("Invalid point_value=%.5f or sl_pips=%.5f for %s", point_value, sl_pips, symbol)
        return si["volume_min"]

    raw_lots = risk_amount / (sl_pips * point_value)

    step  = si["volume_step"]
    lots  = math.floor(raw_lots / step) * step
    lots  = max(lots, si["volume_min"])
    lots  = min(lots, si["volume_max"])
    lots  = round(lots, 2)

    log.debug(
        "%s lot calc: balance=%.2f risk=%.1f%% sl_pts=%.5f pt_val=%.4f → %.2f lots",
        symbol, balance, pct, sl_pips, point_value, lots,
    )
    return lots


# ── trade validation ───────────────────────────────────────────────────────────

def can_open_trade(
    symbol: str,
    all_positions: list[dict],
    max_total: int = None,
    max_per_symbol: int = None,
) -> bool:
    """Check global and per-symbol position limits."""
    max_t = max_total      if max_total      is not None else config.MAX_OPEN_TRADES
    max_s = max_per_symbol if max_per_symbol is not None else config.MAX_TRADES_SYMBOL

    if len(all_positions) >= max_t:
        log.info("Max open trades (%d) reached — skip %s", max_t, symbol)
        return False

    symbol_pos = [p for p in all_positions if p["symbol"] == symbol]
    if len(symbol_pos) >= max_s:
        log.info("Max trades for %s (%d) reached — skip", symbol, max_s)
        return False

    return True


def check_rr(
    entry: float,
    sl: float,
    tp: float,
    direction: str,
    min_rr: float = None,
) -> bool:
    """Return True if the risk:reward ratio meets the minimum requirement."""
    threshold = min_rr if min_rr is not None else config.MIN_RR

    if direction == "buy":
        risk   = abs(entry - sl)
        reward = abs(tp - entry)
    else:
        risk   = abs(sl - entry)
        reward = abs(entry - tp)

    if risk == 0:
        return False

    rr = reward / risk
    ok = rr >= threshold
    if not ok:
        log.debug("RR %.2f below minimum %.2f — skip", rr, threshold)
    return ok


def margin_ok(symbol: str, volume: float, account: dict) -> bool:
    """Rough check that we have enough free margin for the trade."""
    free = account.get("free_margin", 0)
    si   = mt5c.get_symbol_info(symbol)
    if si is None:
        return True  # can't check — let broker reject it

    leverage = account.get("leverage", config.ACCOUNT_LEVERAGE)
    tick     = mt5c.get_tick(symbol)
    price    = ((tick["bid"] + tick["ask"]) / 2) if tick else 1.0
    required = (si["contract_size"] * volume * price) / leverage

    if required > free * 0.8:
        log.warning("%s margin required ~%.2f > free_margin*0.8=%.2f — skip",
                    symbol, required, free * 0.8)
        return False
    return True


# ── trailing stop management ──────────────────────────────────────────────────

def update_trailing_stops(
    positions: list[dict],
    atr_map: dict,
    trail_mult: float = None,
    tf: str = None,
) -> None:
    """
    Move SL towards price as it moves in our favour.

    trail_mult : ATR multiplier for trail distance (0 = disabled)
    atr_map    : {symbol: atr_value} — pre-built by caller
    """
    mult = trail_mult if trail_mult is not None else config.TRAIL_ATR_MULT
    if mult == 0:
        return

    for pos in positions:
        symbol  = pos["symbol"]
        atr_val = atr_map.get(symbol)
        if atr_val is None:
            continue

        trail_dist = atr_val * mult
        tick = mt5c.get_tick(symbol)
        if tick is None:
            continue

        if pos["type"] == "buy":
            current_price = tick["bid"]
            new_sl = current_price - trail_dist
            if pos["sl"] == 0 or new_sl > pos["sl"] + 1e-8:
                mt5c.modify_sl(pos["ticket"], round(new_sl, 5))
                log.debug("Trail BUY %s ticket=%d → SL %.5f", symbol, pos["ticket"], new_sl)

        else:  # sell
            current_price = tick["ask"]
            new_sl = current_price + trail_dist
            if pos["sl"] == 0 or new_sl < pos["sl"] - 1e-8:
                mt5c.modify_sl(pos["ticket"], round(new_sl, 5))
                log.debug("Trail SELL %s ticket=%d → SL %.5f", symbol, pos["ticket"], new_sl)
