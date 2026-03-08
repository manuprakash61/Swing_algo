"""
Main Trader Loop — orchestrates scanning, signal generation,
risk management, order execution, and position management.
"""

import logging
import time
from datetime import datetime

import config
import mt5_client as mt5c
import risk_manager as rm
import strategy as strat

log = logging.getLogger(__name__)


# ── scanner ───────────────────────────────────────────────────────────────────

def scan_all_symbols(account: dict, all_positions: list[dict]) -> int:
    """
    Iterate every symbol. Analyse → validate → execute.
    Returns number of new trades opened.
    """
    opened = 0
    for symbol in config.ALL_SYMBOLS:
        try:
            signal = strat.analyse_symbol(symbol)
            if signal is None:
                continue

            # Check position limits
            if not rm.can_open_trade(symbol, all_positions):
                continue

            # Risk:Reward gate
            if not rm.check_rr(signal.entry, signal.sl, signal.tp, signal.direction):
                continue

            # Calculate position size
            lot = rm.calculate_lot_size(symbol, signal.sl_distance, account)
            if lot <= 0:
                log.warning("%s lot size came out 0 — skip", symbol)
                continue

            # Margin check
            if not rm.margin_ok(symbol, lot, account):
                continue

            # Execute
            result = mt5c.open_trade(
                symbol    = symbol,
                direction = signal.direction,
                volume    = lot,
                sl        = signal.sl,
                tp        = signal.tp,
                comment   = f"AT:{signal.direction[0].upper()}",
            )
            if result:
                log.info(
                    "✓ Trade opened | %s %s | vol=%.2f | SL=%.5f TP=%.5f | ticket=%s",
                    symbol, signal.direction.upper(), lot,
                    signal.sl, signal.tp, result.get("ticket"),
                )
                opened += 1
                # Update local position list so limits count correctly
                all_positions.append({
                    "symbol": symbol, "ticket": result.get("ticket"),
                    "type": signal.direction, "volume": lot,
                    "open_price": signal.entry,
                    "sl": signal.sl, "tp": signal.tp,
                    "profit": 0, "magic": config.MAGIC_NUMBER,
                })

        except Exception as exc:
            log.error("Error analysing %s: %s", symbol, exc, exc_info=True)

    return opened


# ── position manager ──────────────────────────────────────────────────────────

def manage_positions(all_positions: list[dict], atr_map: dict) -> None:
    """
    For each open position:
      1. Check early-exit conditions.
      2. Update trailing stop.
    """
    for pos in list(all_positions):
        symbol = pos["symbol"]
        try:
            signal_bars = mt5c.get_bars(symbol, config.SIGNAL_TF, n=200)
            if signal_bars is None:
                continue

            # Early exit check
            if strat.should_exit_early(pos, signal_bars):
                if mt5c.close_trade(pos):
                    all_positions.remove(pos)
                    log.info("✓ Early exit closed | %s ticket=%d", symbol, pos["ticket"])
                continue

        except Exception as exc:
            log.error("Error managing position %s ticket=%d: %s",
                      symbol, pos.get("ticket"), exc, exc_info=True)

    # Trailing stops (batch update)
    rm.update_trailing_stops(all_positions, atr_map)


# ── ATR snapshot ─────────────────────────────────────────────────────────────

def _build_atr_map(positions: list[dict]) -> dict:
    """Get current ATR for each open symbol (for trailing stops)."""
    atr_map = {}
    seen = set()
    for pos in positions:
        sym = pos["symbol"]
        if sym in seen:
            continue
        seen.add(sym)
        bars = mt5c.get_bars(sym, config.SIGNAL_TF, n=50)
        if bars is not None:
            import indicators as ind
            df = ind.compute_all(bars)
            atr_map[sym] = float(df["atr"].iloc[-1])
    return atr_map


# ── main loop ─────────────────────────────────────────────────────────────────

def run():
    """
    Blocking main loop:
      1. Connect to MT5.
      2. Every SCAN_INTERVAL_SECONDS:
           a. Refresh account info.
           b. Manage existing positions (exit, trail).
           c. Scan all symbols for new signals.
      3. Sleep and repeat.
    """
    logging.basicConfig(
        level   = getattr(logging, config.LOG_LEVEL),
        format  = "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt = "%Y-%m-%d %H:%M:%S",
    )

    log.info("═" * 60)
    log.info("  MT5 Algo Trader — starting up")
    log.info("  Symbols : %d  |  Risk: %.1f%%  |  Max trades: %d",
             len(config.ALL_SYMBOLS), config.RISK_PERCENT, config.MAX_OPEN_TRADES)
    log.info("═" * 60)

    if not mt5c.connect():
        log.critical("Cannot connect to MT5. Exiting.")
        return

    try:
        cycle = 0
        while True:
            cycle += 1
            log.info("── Cycle %d  %s ──", cycle, datetime.now().strftime("%H:%M:%S"))

            # ── account snapshot ──────────────────────────────────────
            account = mt5c.get_account()
            if not account:
                log.error("Failed to read account info — retrying next cycle")
                time.sleep(config.SCAN_INTERVAL_SECONDS)
                continue

            log.info(
                "Account: balance=%.2f  equity=%.2f  free_margin=%.2f  leverage=1:%d",
                account["balance"], account["equity"],
                account["free_margin"], account["leverage"],
            )

            # ── open positions ────────────────────────────────────────
            all_positions = mt5c.get_open_positions()
            log.info("Open positions: %d", len(all_positions))

            # ── manage existing ───────────────────────────────────────
            if all_positions:
                atr_map = _build_atr_map(all_positions)
                manage_positions(all_positions, atr_map)
                # Refresh after possible exits
                all_positions = mt5c.get_open_positions()

            # ── scan for new entries ──────────────────────────────────
            opened = scan_all_symbols(account, all_positions)
            log.info("New trades this cycle: %d", opened)

            log.info("Sleeping %ds...\n", config.SCAN_INTERVAL_SECONDS)
            time.sleep(config.SCAN_INTERVAL_SECONDS)

    except KeyboardInterrupt:
        log.info("Interrupted by user — shutting down.")
    finally:
        mt5c.disconnect()
