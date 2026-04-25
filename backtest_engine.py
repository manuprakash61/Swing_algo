"""
Backtest Engine for Adaptive Mean Reversion Strategy
=====================================================
Runs a vectorised event-driven simulation on historical OHLCV CSV data.

Usage:
    python backtest_engine.py --file EURUSD_H1.csv --trend-file EURUSD_H4.csv
    python backtest_engine.py --file EURUSD_H1.csv  # single-TF mode (no MTF alignment)

CSV format expected:
    time,open,high,low,close,volume
    2024-01-01 00:00:00,1.10500,1.10600,1.10400,1.10550,1000
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from strategy_core import align_timeframes, compute_indicators, generate_signals

# ── default parameters ────────────────────────────────────────────────────────

DEFAULT_PARAMS = {
    'ema_fast':        50,
    'ema_slow':        200,
    'bb_period':       20,
    'bb_std':          2.0,
    'rsi_period':      14,
    'atr_period':      14,
    'atr_sl_mult':     1.5,
    'rr_ratio':        2.0,
    'rsi_oversold':    35,
    'rsi_overbought':  65,
    'atr_min_filter':  0.5,
}


# ── data loading ──────────────────────────────────────────────────────────────

def load_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=['time'], index_col='time')
    df.columns = [c.lower() for c in df.columns]
    required = {'open', 'high', 'low', 'close'}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"CSV missing columns: {missing}")
    df.sort_index(inplace=True)
    return df


# ── backtest simulation ───────────────────────────────────────────────────────

def backtest(
    df_signal: pd.DataFrame,
    df_trend: pd.DataFrame = None,
    params: dict = None,
    initial_balance: float = 10_000.0,
    risk_pct: float = 1.0,
    commission_pct: float = 0.0002,   # 2 pips per side on forex
) -> dict:
    """
    Event-driven vectorised backtest.

    Returns a results dict with:
        equity_curve, trades, metrics
    """
    p = params or DEFAULT_PARAMS

    # Build signal dataframe
    if df_trend is not None:
        df = align_timeframes(df_trend, df_signal, p)
    else:
        df = compute_indicators(df_signal, p)
        df = generate_signals(df, p)

    df = df.dropna(subset=['signal', 'atr', 'sl_long', 'tp_long'])

    balance  = initial_balance
    equity   = [balance]
    trades   = []
    position = None   # dict when in a trade

    for ts, row in df.iterrows():
        # ── manage open position ──────────────────────────────────────────
        if position is not None:
            hit_sl = hit_tp = False
            if position['direction'] == 'long':
                hit_sl = row['low']  <= position['sl']
                hit_tp = row['high'] >= position['tp']
            else:
                hit_sl = row['high'] >= position['sl']
                hit_tp = row['low']  <= position['tp']

            if hit_tp or hit_sl:
                exit_price = position['tp'] if hit_tp else position['sl']
                pnl_pts    = (exit_price - position['entry']) if position['direction'] == 'long' \
                             else (position['entry'] - exit_price)
                pnl        = pnl_pts * position['lots'] * position['point_value']
                pnl       -= abs(exit_price * position['lots'] * commission_pct)  # exit commission
                balance   += pnl

                trades.append({
                    'entry_time':  position['entry_time'],
                    'exit_time':   ts,
                    'direction':   position['direction'],
                    'entry':       position['entry'],
                    'exit':        exit_price,
                    'sl':          position['sl'],
                    'tp':          position['tp'],
                    'lots':        position['lots'],
                    'pnl':         pnl,
                    'result':      'win' if hit_tp else 'loss',
                    'balance':     balance,
                })
                position = None

        # ── check for new entry ───────────────────────────────────────────
        if position is None and row['signal'] != 0:
            direction = 'long' if row['signal'] == 1 else 'short'

            if direction == 'long':
                sl = row['sl_long']
                tp = row['tp_long']
            else:
                sl = row['sl_short']
                tp = row['tp_short']

            sl_dist = abs(row['close'] - sl)
            if sl_dist <= 0:
                continue

            # Fixed-pip lot sizing (approximate — 1 lot = $10/pip on 5-digit pairs)
            risk_amt   = balance * risk_pct / 100
            point_val  = 10.0
            lots       = round(risk_amt / (sl_dist * 10000 * point_val / 10), 2)
            lots       = max(lots, 0.01)

            # Entry commission
            commission = row['close'] * lots * commission_pct
            balance   -= commission

            position = {
                'direction':   direction,
                'entry':       row['close'],
                'entry_time':  ts,
                'sl':          sl,
                'tp':          tp,
                'lots':        lots,
                'point_value': point_val,
            }

        equity.append(balance)

    # Close any open trade at last bar's close
    if position is not None:
        last = df.iloc[-1]
        exit_price = last['close']
        pnl_pts    = (exit_price - position['entry']) if position['direction'] == 'long' \
                     else (position['entry'] - exit_price)
        pnl        = pnl_pts * position['lots'] * position['point_value']
        balance   += pnl
        trades.append({
            'entry_time':  position['entry_time'],
            'exit_time':   df.index[-1],
            'direction':   position['direction'],
            'entry':       position['entry'],
            'exit':        exit_price,
            'sl':          position['sl'],
            'tp':          position['tp'],
            'lots':        position['lots'],
            'pnl':         pnl,
            'result':      'open_close',
            'balance':     balance,
        })

    trades_df   = pd.DataFrame(trades)
    equity_s    = pd.Series(equity)
    metrics     = _compute_metrics(trades_df, equity_s, initial_balance)

    return {
        'equity_curve': equity_s,
        'trades':       trades_df,
        'metrics':      metrics,
    }


# ── metrics ───────────────────────────────────────────────────────────────────

def _compute_metrics(trades: pd.DataFrame, equity: pd.Series, initial: float) -> dict:
    if trades.empty:
        return {'error': 'No trades generated'}

    wins    = trades[trades['result'] == 'win']
    losses  = trades[trades['result'] == 'loss']
    total   = len(trades)
    win_pct = len(wins) / total * 100 if total else 0

    avg_win  = wins['pnl'].mean()  if not wins.empty  else 0
    avg_loss = losses['pnl'].mean() if not losses.empty else 0
    profit_factor = (wins['pnl'].sum() / abs(losses['pnl'].sum())
                     if not losses.empty and losses['pnl'].sum() != 0 else float('inf'))

    net_pnl    = trades['pnl'].sum()
    total_ret  = net_pnl / initial * 100

    # Max drawdown
    rolling_max = equity.cummax()
    drawdown    = (equity - rolling_max) / rolling_max * 100
    max_dd      = drawdown.min()

    # Expectancy
    expectancy = (win_pct/100 * avg_win) + ((1 - win_pct/100) * avg_loss)

    return {
        'total_trades':    total,
        'wins':            len(wins),
        'losses':          len(losses),
        'win_rate_pct':    round(win_pct, 2),
        'avg_win':         round(avg_win, 2),
        'avg_loss':        round(avg_loss, 2),
        'profit_factor':   round(profit_factor, 2),
        'net_pnl':         round(net_pnl, 2),
        'total_return_pct':round(total_ret, 2),
        'max_drawdown_pct':round(max_dd, 2),
        'expectancy':      round(expectancy, 2),
        'final_balance':   round(trades['balance'].iloc[-1], 2),
    }


# ── sensitivity scan ─────────────────────────────────────────────────────────

def parameter_sensitivity(
    df_signal: pd.DataFrame,
    df_trend: pd.DataFrame = None,
    param_grid: dict = None,
) -> pd.DataFrame:
    """
    Sweep key parameters and return a ranked results DataFrame.

    param_grid example:
        {'atr_sl_mult': [1.0, 1.5, 2.0], 'rr_ratio': [1.5, 2.0, 2.5]}
    """
    import itertools

    grid = param_grid or {
        'atr_sl_mult': [1.0, 1.5, 2.0],
        'rr_ratio':    [1.5, 2.0, 2.5],
        'rsi_oversold': [30, 35, 40],
    }

    keys   = list(grid.keys())
    values = list(grid.values())
    rows   = []

    for combo in itertools.product(*values):
        p = DEFAULT_PARAMS.copy()
        p.update(dict(zip(keys, combo)))
        result = backtest(df_signal, df_trend, params=p)
        m = result['metrics']
        if 'error' in m:
            continue
        row = dict(zip(keys, combo))
        row.update(m)
        rows.append(row)

    if not rows:
        return pd.DataFrame()

    df_results = pd.DataFrame(rows)
    return df_results.sort_values('profit_factor', ascending=False).reset_index(drop=True)


# ── CLI ───────────────────────────────────────────────────────────────────────

def _print_metrics(metrics: dict):
    print("\n" + "═" * 50)
    print("  BACKTEST RESULTS")
    print("═" * 50)
    for k, v in metrics.items():
        print(f"  {k:<22} {v}")
    print("═" * 50 + "\n")


def main():
    parser = argparse.ArgumentParser(description="Backtest mean-reversion strategy")
    parser.add_argument('--file',       required=True, help='Signal TF CSV (e.g. H1)')
    parser.add_argument('--trend-file', default=None,  help='Trend TF CSV (e.g. H4) — optional')
    parser.add_argument('--balance',    type=float, default=10_000, help='Starting balance')
    parser.add_argument('--risk',       type=float, default=1.0,    help='Risk %% per trade')
    parser.add_argument('--sweep',      action='store_true',        help='Run parameter sweep')
    args = parser.parse_args()

    print(f"Loading {args.file}...")
    df_signal = load_csv(args.file)

    df_trend = None
    if args.trend_file:
        print(f"Loading trend TF {args.trend_file}...")
        df_trend = load_csv(args.trend_file)

    if args.sweep:
        print("Running parameter sensitivity sweep...")
        results = parameter_sensitivity(df_signal, df_trend)
        if results.empty:
            print("No trades generated across any parameter set.")
            sys.exit(1)
        print(results.to_string(index=False))
        out = Path(args.file).stem + '_sensitivity.csv'
        results.to_csv(out, index=False)
        print(f"\nSaved to {out}")
    else:
        result  = backtest(df_signal, df_trend,
                           initial_balance=args.balance, risk_pct=args.risk)
        _print_metrics(result['metrics'])

        if not result['trades'].empty:
            out = Path(args.file).stem + '_trades.csv'
            result['trades'].to_csv(out, index=False)
            print(f"Trade log saved to {out}")


if __name__ == '__main__':
    main()
