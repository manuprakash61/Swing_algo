# MT5 Algo Trader

A fully automated trading bot for MetaTrader 5 that scans forex and commodity
pairs, identifies high-probability buy/short setups, sizes positions using
account balance and leverage, and manages exits dynamically.

---

## Features

| Feature | Detail |
|---|---|
| **Multi-symbol scanner** | Forex + commodities, configurable list |
| **Multi-timeframe analysis** | Trend (H1) → Range (H4) → Entry (M15) |
| **Technical indicators** | EMA, ATR, RSI, MACD, Stochastic, ADX, Bollinger Bands |
| **Candle patterns** | Engulfing, Hammer, Shooting Star confirmation |
| **Risk management** | Fixed % risk per trade, leverage-aware lot sizing |
| **Position limits** | Global max and per-symbol max open trades |
| **Smart exits** | Fixed SL/TP + trend-reversal early exit |
| **Trailing stop** | ATR-based trailing stop (configurable multiplier) |
| **Margin check** | Pre-trade free-margin validation |

---

## Project Structure

```
Swing_algo/
├── main.py          # Entry point — python main.py
├── config.py        # All settings (symbols, risk, strategy params)
├── mt5_client.py    # MT5 connection, data fetching, order execution
├── indicators.py    # EMA, ATR, RSI, MACD, Stochastic, ADX, BB, patterns
├── strategy.py      # Signal generation + early exit logic
├── risk_manager.py  # Lot size calc, position limits, trailing stops
├── trader.py        # Main scan loop + position management
└── requirements.txt
```

---

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

> **Note:** `MetaTrader5` library only works on **Windows** (64-bit Python).
> Run this bot on a Windows machine or VM that has MT5 installed.

### 2. Configure `config.py`

```python
MT5_LOGIN    = 123456          # Your MT5 account number
MT5_PASSWORD = "yourpassword"
MT5_SERVER   = "ICMarkets-Demo"  # Your broker's server name
```

Adjust strategy and risk settings as needed:

```python
RISK_PERCENT    = 1.0   # % of balance per trade
MAX_OPEN_TRADES = 5
SL_ATR_MULT     = 1.5   # Stop loss = 1.5× ATR
TP_ATR_MULT     = 3.0   # Take profit = 3× ATR  (2:1 R:R)
TRAIL_ATR_MULT  = 1.0   # 0 = disable trailing stop
```

### 3. Run

```bash
python main.py
```

---

## How It Works

```
Every SCAN_INTERVAL_SECONDS (default: 60s)
│
├── Read account: balance, equity, free margin, leverage
│
├── Manage open positions
│   ├── Early exit? (trend reversal / momentum exhaustion)
│   └── Update trailing stop (ATR-based)
│
└── Scan each symbol
    ├── [H1]  Trend filter: EMA stack + ADX > 20
    ├── [H4]  Range filter: NOT in Bollinger squeeze
    ├── [M15] Entry signals (need ≥2 of 3):
    │         • RSI oversold/overbought recovery
    │         • MACD histogram cross
    │         • Stochastic cross in OB/OS zone
    ├── [M15] Candle pattern confirmation (optional)
    ├── Risk:Reward check (default ≥ 1.5)
    ├── Lot size = (Balance × Risk%) / (SL_points × pip_value)
    ├── Margin check
    └── Execute market order with SL & TP
```

---

## Signal Logic

### BUY
- Close > EMA21 > EMA50 on H1
- ADX > 20 (trend is strong)
- Not in BB squeeze (H4)
- RSI was < 35, now rising OR MACD hist cross positive OR Stoch OS crossover
- Hammer / Bullish engulfing on M15 (if `USE_CANDLE_CONFIRM=True`)

### SELL (SHORT)
- Close < EMA21 < EMA50 on H1
- ADX > 20
- Not in BB squeeze
- RSI was > 65, now falling OR MACD hist cross negative OR Stoch OB crossover
- Shooting Star / Bearish engulfing on M15

---

## Risk Management Details

| Parameter | Default | Meaning |
|---|---|---|
| `RISK_PERCENT` | 1.0 | % of balance at risk per trade |
| `MAX_OPEN_TRADES` | 5 | Max simultaneous positions |
| `MAX_TRADES_SYMBOL` | 1 | Max positions per symbol |
| `SL_ATR_MULT` | 1.5 | SL = entry ± 1.5 × ATR |
| `TP_ATR_MULT` | 3.0 | TP = entry ± 3.0 × ATR |
| `TRAIL_ATR_MULT` | 1.0 | Trail SL by 1× ATR from price |
| `MIN_RR` | 1.5 | Skip if reward:risk < 1.5 |

Lot size formula:
```
lot = (balance × risk%) / (sl_distance_points × point_value_per_lot)
```
Capped to broker's `volume_min` / `volume_max` / `volume_step`.

---

## Disclaimer

This bot is for educational and research purposes only.
**Trading leveraged instruments carries significant risk of loss.**
Always test on a demo account before going live.
The authors accept no liability for financial losses.
