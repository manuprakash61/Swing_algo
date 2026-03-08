"""
Risk Manager — calculates lot sizes, validates trades against account rules,
and manages trailing stops.
"""

import logging
import math

import config
import mt5_client as mt5c

log = logging.getLogger(__name__)


# ── lot-size calculation ───────────────────────────────────────────────────────

def calculate_lot_size(
    symbol: str,
    sl_pips: float,         # stop-loss distance in price points (NOT pips)
    account: dict,
) -> float:
    """
    Calculate position volume so that a stop-loss hit costs exactly
    RISK_PERCENT % of account balance.

    Formula:
        risk_amount   = balance * risk_percent / 100
        pip_value     = tick_value / tick_size   (value per 1 lot per 1 point)
        lots          = risk_amount / (sl_pips * pip_value * contract_size)
    """
    si = mt5c.get_symbol_info(symbol)
    if si is None:
        return si["volume_min"] if si else 0.01

    balance  = account.get("balance", 1000)
    leverage = account.get("leverage", config.ACCOUNT_LEVERAGE) if config.USE_ACCOUNT_LEVERAGE else config.ACCOUNT_LEVERAGE

    risk_amount = balance * config.RISK_PERCENT / 100.0

    # Value of 1 point move for 1 lot
    tick_value  = si["tick_value"]
    tick_size   = si["tick_size"]
    point_value = tick_value / tick_size  # $ per lot per 1-point move

    if point_value <= 0 or sl_pips <= 0:
        log.warning("Invalid point_value=%.5f or sl_pips=%.5f for %s", point_value, sl_pips, symbol)
        return si["volume_min"]

    raw_lots = risk_amount / (sl_pips * point_value)

    # Round to broker's volume step
    step  = si["volume_step"]
    lots  = math.floor(raw_lots / step) * step
    lots  = max(lots, si["volume_min"])
    lots  = min(lots, si["volume_max"])
    lots  = round(lots, 2)

    log.debug(
        "%s lot calc: balance=%.2f risk=%.2f sl_pts=%.5f pt_val=%.4f → %.2f lots",
        symbol, balance, risk_amount, sl_pips, point_value, lots,
    )
    return lots


# ── trade validation ───────────────────────────────────────────────────────────

def can_open_trade(symbol: str, all_positions: list[dict]) -> bool:
    """Check global and per-symbol position limits."""
    if len(all_positions) >= config.MAX_OPEN_TRADES:
        log.info("Max open trades reached (%d). Skipping %s.", config.MAX_OPEN_TRADES, symbol)
        return False

    symbol_pos = [p for p in all_positions if p["symbol"] == symbol]
    if len(symbol_pos) >= config.MAX_TRADES_SYMBOL:
        log.info("Max trades for %s reached (%d). Skipping.", symbol, config.MAX_TRADES_SYMBOL)
        return False

    return True


def check_rr(entry: float, sl: float, tp: float, direction: str) -> bool:
    """Return True if the risk:reward ratio meets the minimum requirement."""
    if direction == "buy":
        risk   = abs(entry - sl)
        reward = abs(tp - entry)
    else:
        risk   = abs(sl - entry)
        reward = abs(entry - tp)

    if risk == 0:
        return False

    rr = reward / risk
    ok = rr >= config.MIN_RR
    if not ok:
        log.debug("RR %.2f below minimum %.2f — skipping", rr, config.MIN_RR)
    return ok


def margin_ok(symbol: str, volume: float, account: dict) -> bool:
    """Rough check that we have enough free margin for the trade."""
    free = account.get("free_margin", 0)
    si   = mt5c.get_symbol_info(symbol)
    if si is None:
        return True  # can't check — let broker reject it

    leverage = account.get("leverage", config.ACCOUNT_LEVERAGE)
    # Approximate required margin = (contract_size * volume * price) / leverage
    tick = mt5c.get_tick(symbol)
    price = ((tick["bid"] + tick["ask"]) / 2) if tick else 1.0
    required = (si["contract_size"] * volume * price) / leverage

    if required > free * 0.8:   # keep 20 % buffer
        log.warning("%s margin required ~%.2f > free*0.8=%.2f — skipping",
                    symbol, required, free * 0.8)
        return False
    return True


# ── trailing stop management ──────────────────────────────────────────────────

def update_trailing_stops(positions: list[dict], atr_map: dict[str, float]) -> None:
    """
    Move SL up (buy) or down (sell) as price moves in our favour.
    atr_map: {symbol: current_atr_value}
    """
    if config.TRAIL_ATR_MULT == 0:
        return

    for pos in positions:
        symbol = pos["symbol"]
        atr_val = atr_map.get(symbol)
        if atr_val is None:
            continue

        trail_dist = atr_val * config.TRAIL_ATR_MULT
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
