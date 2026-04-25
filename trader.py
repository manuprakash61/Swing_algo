"""
Main Trader Loop — orchestrates swing + scalp scanning, signal generation,
risk management, order execution, and position management.

Both modes share the same MT5 connection and run in a single thread.
Scalp cycles are nested inside the swing interval so they fire more often.
"""

import logging
import time
from datetime import datetime

import config
import mt5_client as mt5c
import risk_manager as rm
import scalp_strategy as scalp

# Select swing strategy at startup based on config flag
if config.SWING_STRATEGY_MODE == "mean_reversion":
    import mean_reversion_strategy as strat
else:
    import strategy as strat

log = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════════════════════
# SWING helpers
# ══════════════════════════════════════════════════════════════════════════════

def _swing_positions(all_positions: list[dict]) -> list[dict]:
    return [p for p in all_positions if p["magic"] == config.MAGIC_NUMBER]


def _scan_swing(account: dict, all_positions: list[dict]) -> int:
    """Scan all symbols for swing signals. Returns count of trades opened."""
    if config.ONE_TRADE_AT_A_TIME and len(all_positions) > 0:
        log.info("[SWING] Position active (%d open) — skip scan", len(all_positions))
        return 0

    swing_pos = _swing_positions(all_positions)
    opened = 0

    for symbol in config.ALL_SYMBOLS:
        try:
            signal = strat.analyse_symbol(symbol)
            if signal is None:
                continue

            if not rm.can_open_trade(symbol, swing_pos,
                                      max_total=config.MAX_OPEN_TRADES,
                                      max_per_symbol=config.MAX_TRADES_SYMBOL):
                continue

            if not rm.check_rr(signal.entry, signal.sl, signal.tp, signal.direction):
                continue

            lot = rm.calculate_lot_size(symbol, signal.sl_distance, account,
                                        risk_pct=config.RISK_PERCENT)
            if lot <= 0:
                continue

            if not rm.margin_ok(symbol, lot, account):
                continue

            result = mt5c.open_trade(
                symbol    = symbol,
                direction = signal.direction,
                volume    = lot,
                sl        = signal.sl,
                tp        = signal.tp,
                comment   = f"SW:{signal.direction[0].upper()}",
                magic     = config.MAGIC_NUMBER,
            )
            if result:
                log.info(
                    "[SWING] ✓ %s %s vol=%.2f SL=%.5f TP=%.5f ticket=%s",
                    symbol, signal.direction.upper(), lot,
                    signal.sl, signal.tp, result.get("ticket"),
                )
                opened += 1
                swing_pos.append({
                    "symbol": symbol, "ticket": result.get("ticket"),
                    "type": signal.direction, "volume": lot,
                    "open_price": signal.entry,
                    "sl": signal.sl, "tp": signal.tp,
                    "profit": 0, "magic": config.MAGIC_NUMBER,
                })

        except Exception as exc:
            log.error("[SWING] Error analysing %s: %s", symbol, exc, exc_info=True)

    return opened


def _manage_swing(all_positions: list[dict]) -> None:
    """Early exit + trailing stop for swing positions."""
    swing_pos = _swing_positions(all_positions)
    atr_map = _build_atr_map(swing_pos, config.SIGNAL_TF)

    for pos in list(swing_pos):
        symbol = pos["symbol"]
        try:
            bars = mt5c.get_bars(symbol, config.SIGNAL_TF, n=200)
            if bars is None:
                continue
            if strat.should_exit_early(pos, bars):
                if mt5c.close_trade(pos):
                    all_positions[:] = [p for p in all_positions
                                        if p["ticket"] != pos["ticket"]]
                    log.info("[SWING] ✓ Early exit %s ticket=%d", symbol, pos["ticket"])
        except Exception as exc:
            log.error("[SWING] manage error %s: %s", symbol, exc, exc_info=True)

    rm.update_trailing_stops(swing_pos, atr_map,
                              trail_mult=config.TRAIL_ATR_MULT,
                              tf=config.SIGNAL_TF)


# ══════════════════════════════════════════════════════════════════════════════
# SCALP helpers
# ══════════════════════════════════════════════════════════════════════════════

def _scalp_positions(all_positions: list[dict]) -> list[dict]:
    return [p for p in all_positions if p["magic"] == config.MAGIC_NUMBER_SCALP]


def _scan_scalp(account: dict, all_positions: list[dict]) -> int:
    """Scan all symbols for scalp signals. Returns count of trades opened."""
    if config.ONE_TRADE_AT_A_TIME and len(all_positions) > 0:
        log.info("[SCALP] Position active (%d open) — skip scan", len(all_positions))
        return 0

    scalp_pos = _scalp_positions(all_positions)
    opened = 0

    for symbol in config.ALL_SYMBOLS:
        try:
            signal = scalp.analyse_symbol(symbol)
            if signal is None:
                continue

            if not rm.can_open_trade(symbol, scalp_pos,
                                      max_total=config.SCALP_MAX_OPEN_TRADES,
                                      max_per_symbol=config.SCALP_MAX_TRADES_SYMBOL):
                continue

            if not rm.check_rr(signal.entry, signal.sl, signal.tp, signal.direction,
                                min_rr=config.SCALP_MIN_RR):
                continue

            lot = rm.calculate_lot_size(symbol, signal.sl_distance, account,
                                        risk_pct=config.SCALP_RISK_PERCENT)
            if lot <= 0:
                continue

            if not rm.margin_ok(symbol, lot, account):
                continue

            result = mt5c.open_trade(
                symbol    = symbol,
                direction = signal.direction,
                volume    = lot,
                sl        = signal.sl,
                tp        = signal.tp,
                comment   = f"SC:{signal.direction[0].upper()}",
                magic     = config.MAGIC_NUMBER_SCALP,
            )
            if result:
                log.info(
                    "[SCALP] ✓ %s %s vol=%.2f SL=%.5f TP=%.5f ticket=%s",
                    symbol, signal.direction.upper(), lot,
                    signal.sl, signal.tp, result.get("ticket"),
                )
                opened += 1
                scalp_pos.append({
                    "symbol": symbol, "ticket": result.get("ticket"),
                    "type": signal.direction, "volume": lot,
                    "open_price": signal.entry,
                    "sl": signal.sl, "tp": signal.tp,
                    "profit": 0, "magic": config.MAGIC_NUMBER_SCALP,
                })

        except Exception as exc:
            log.error("[SCALP] Error analysing %s: %s", symbol, exc, exc_info=True)

    return opened


def _manage_scalp(all_positions: list[dict]) -> None:
    """Early exit + trailing stop for scalp positions (M1 based)."""
    scalp_pos = _scalp_positions(all_positions)
    atr_map = _build_atr_map(scalp_pos, config.SCALP_SIGNAL_TF)

    for pos in list(scalp_pos):
        symbol = pos["symbol"]
        try:
            bars = mt5c.get_bars(symbol, config.SCALP_SIGNAL_TF, n=100)
            if bars is None:
                continue
            if scalp.should_exit_early(pos, bars):
                if mt5c.close_trade(pos):
                    all_positions[:] = [p for p in all_positions
                                        if p["ticket"] != pos["ticket"]]
                    log.info("[SCALP] ✓ Early exit %s ticket=%d", symbol, pos["ticket"])
        except Exception as exc:
            log.error("[SCALP] manage error %s: %s", symbol, exc, exc_info=True)

    rm.update_trailing_stops(scalp_pos, atr_map,
                              trail_mult=config.SCALP_TRAIL_ATR_MULT,
                              tf=config.SCALP_SIGNAL_TF)


# ══════════════════════════════════════════════════════════════════════════════
# Shared utility
# ══════════════════════════════════════════════════════════════════════════════

def _build_atr_map(positions: list[dict], timeframe: str) -> dict:
    import indicators as ind
    atr_map = {}
    seen = set()
    for pos in positions:
        sym = pos["symbol"]
        if sym in seen:
            continue
        seen.add(sym)
        bars = mt5c.get_bars(sym, timeframe, n=50)
        if bars is not None:
            df = ind.compute_all(bars)
            atr_map[sym] = float(df["atr"].iloc[-1])
    return atr_map


# ══════════════════════════════════════════════════════════════════════════════
# Main loop
# ══════════════════════════════════════════════════════════════════════════════

def run():
    """
    Unified main loop.

    Structure (default config):
      Every 10s  → scalp manage + scalp scan  (if ENABLE_SCALP)
      Every 60s  → swing manage + swing scan  (if ENABLE_SWING)

    Both modes run in a single thread using a sub-cycle counter.
    """
    logging.basicConfig(
        level   = getattr(logging, config.LOG_LEVEL),
        format  = "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt = "%Y-%m-%d %H:%M:%S",
    )

    modes = []
    if config.ENABLE_SWING:
        modes.append("SWING")
    if config.ENABLE_SCALP:
        modes.append("SCALP")

    log.info("═" * 65)
    log.info("  MT5 Algo Trader")
    log.info("  Modes   : %s", " + ".join(modes) if modes else "NONE")
    log.info("  Symbols : %d", len(config.ALL_SYMBOLS))
    if config.ENABLE_SWING:
        log.info("  Swing   : strategy=%s  risk=%.1f%%  max=%d  SL×%.1f  TP×%.1f  TF=%s/%s/%s",
                 config.SWING_STRATEGY_MODE,
                 config.RISK_PERCENT, config.MAX_OPEN_TRADES,
                 config.SL_ATR_MULT, config.TP_ATR_MULT,
                 config.SIGNAL_TF, config.TREND_TF, config.RANGE_TF)
    if config.ENABLE_SCALP:
        log.info("  Scalp   : risk=%.1f%%  max=%d  SL×%.1f  TP×%.1f  TF=%s/%s/%s  hrs=%s-%s UTC",
                 config.SCALP_RISK_PERCENT, config.SCALP_MAX_OPEN_TRADES,
                 config.SCALP_SL_ATR_MULT, config.SCALP_TP_ATR_MULT,
                 config.SCALP_SIGNAL_TF, config.SCALP_TREND_TF, config.SCALP_RANGE_TF,
                 config.SCALP_ACTIVE_HOURS[0], config.SCALP_ACTIVE_HOURS[-1])
    log.info("═" * 65)

    if not mt5c.connect():
        log.critical("Cannot connect to MT5. Exiting.")
        return

    scalp_interval  = config.SCALP_SCAN_INTERVAL_SECONDS
    swing_interval  = config.SCAN_INTERVAL_SECONDS
    # How many scalp cycles per swing cycle
    scalp_per_swing = max(1, swing_interval // scalp_interval)

    try:
        cycle      = 0
        scalp_tick = 0

        while True:
            cycle += 1
            scalp_tick += 1
            now = datetime.now().strftime("%H:%M:%S")

            # ── account (re-read every scalp cycle) ───────────────────
            account = mt5c.get_account()
            if not account:
                log.error("Cannot read account — skip cycle %d", cycle)
                time.sleep(scalp_interval)
                continue

            # ── all positions (both swing + scalp) ────────────────────
            all_positions = mt5c.get_open_positions()
            sw = len(_swing_positions(all_positions))
            sc = len(_scalp_positions(all_positions))
            log.info("── Cycle %d  %s  |  balance=%.2f  |  open: swing=%d scalp=%d ──",
                     cycle, now, account["balance"], sw, sc)

            # ── scalp cycle ───────────────────────────────────────────
            if config.ENABLE_SCALP:
                _manage_scalp(all_positions)
                all_positions = mt5c.get_open_positions()
                n = _scan_scalp(account, all_positions)
                if n:
                    log.info("[SCALP] New trades: %d", n)

            # ── swing cycle (every Nth scalp cycle) ───────────────────
            if config.ENABLE_SWING and scalp_tick >= scalp_per_swing:
                scalp_tick = 0
                _manage_swing(all_positions)
                all_positions = mt5c.get_open_positions()
                n = _scan_swing(account, all_positions)
                if n:
                    log.info("[SWING] New trades: %d", n)

            time.sleep(scalp_interval)

    except KeyboardInterrupt:
        log.info("Interrupted — shutting down.")
    finally:
        mt5c.disconnect()
