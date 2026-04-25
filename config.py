"""
Configuration for MT5 Algo Trader
All settings for account, pairs, risk, and strategy.
"""

# ─── MT5 Account ──────────────────────────────────────────────────────────────
MT5_LOGIN    = 0           # Your MT5 account number
MT5_PASSWORD = ""          # Your MT5 password
MT5_SERVER   = ""          # Broker server, e.g. "ICMarkets-Demo"
MT5_PATH     = ""          # Optional: path to terminal64.exe

# ─── Symbols to Trade ─────────────────────────────────────────────────────────
FOREX_PAIRS = [
    "EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD",
    "USDCHF", "NZDUSD", "EURGBP", "EURJPY", "GBPJPY",
]

COMMODITY_PAIRS = [
    "XAUUSD",   # Gold
    "XAGUSD",   # Silver
    "USOIL",    # WTI Crude Oil
    "UKOIL",    # Brent Crude Oil
    "XPTUSD",   # Platinum
]

ALL_SYMBOLS = FOREX_PAIRS + COMMODITY_PAIRS

# ─── Timeframes ───────────────────────────────────────────────────────────────
SIGNAL_TF   = "M15"   # Signal timeframe (entry confirmation)
TREND_TF    = "H1"    # Trend timeframe (direction filter)
RANGE_TF    = "H4"    # Range detection timeframe

# ─── Risk Management ──────────────────────────────────────────────────────────
RISK_PERCENT      = 1.0    # % of balance risked per trade
MAX_OPEN_TRADES   = 5      # Maximum simultaneous open positions
MAX_TRADES_SYMBOL = 1      # Max open positions per symbol
ACCOUNT_LEVERAGE  = 100    # Account leverage (set by broker, read from MT5)
USE_ACCOUNT_LEVERAGE = True  # If True, read leverage from MT5 account

# Stop loss / take profit (in ATR multiples)
SL_ATR_MULT   = 1.5   # Stop loss = 1.5 × ATR
TP_ATR_MULT   = 3.0   # Take profit = 3.0 × ATR  (RR = 2:1)
TRAIL_ATR_MULT = 1.0  # Trailing stop = 1.0 × ATR (0 = disabled)

# Minimum R:R to take a trade
MIN_RR = 1.5

# ─── Strategy Parameters ──────────────────────────────────────────────────────
# Trend filter
EMA_FAST   = 21
EMA_SLOW   = 50
ADX_PERIOD = 14
ADX_MIN    = 20       # Only trade if ADX > this (trending market)

# RSI
RSI_PERIOD    = 14
RSI_OVERBOUGHT = 65
RSI_OVERSOLD  = 35

# MACD
MACD_FAST   = 12
MACD_SLOW   = 26
MACD_SIGNAL = 9

# Stochastic
STOCH_K     = 5
STOCH_D     = 3
STOCH_SLOW  = 3
STOCH_OB    = 80
STOCH_OS    = 20

# Bollinger Bands (range detection)
BB_PERIOD = 20
BB_STD    = 2.0
BB_SQUEEZE_RATIO = 0.6   # BB width / ATR; below this = squeeze (ranging)

# ATR
ATR_PERIOD = 14

# Candle patterns
USE_CANDLE_CONFIRM = True   # Require candle-pattern confirmation

# ─── Execution ────────────────────────────────────────────────────────────────
MAGIC_NUMBER       = 202501   # Unique ID for swing orders
MAGIC_NUMBER_SCALP = 202502   # Unique ID for scalp orders
DEVIATION          = 10       # Max price deviation in points
MAX_RETRIES        = 3        # Order retry attempts

# ─── Scanner ──────────────────────────────────────────────────────────────────
SCAN_INTERVAL_SECONDS       = 60   # Swing: rescan interval (seconds)
SCALP_SCAN_INTERVAL_SECONDS = 10   # Scalp: rescan interval (seconds)
LOG_LEVEL = "INFO"                 # DEBUG | INFO | WARNING | ERROR

# ─── Mode ─────────────────────────────────────────────────────────────────────
# Set either/both to True to enable that mode.
ENABLE_SWING  = True    # Swing trading  (M15 signal / H1 trend / H4 range)
ENABLE_SCALP  = True    # Scalping       (M1 signal  / M5 trend / M15 range)

# If True: no new trade (swing OR scalp) is opened while any position is active.
# The bot waits until the current trade is fully closed before looking for the next.
ONE_TRADE_AT_A_TIME = True

# ─── Swing Strategy Selector ──────────────────────────────────────────────────
# "classic"        → strategy.py          (EMA + MACD + Stochastic + ADX)
# "mean_reversion" → mean_reversion_strategy.py  (BB mean-reversion + RSI + ATR)
SWING_STRATEGY_MODE = "mean_reversion"

# ─── Mean-Reversion Parameters ────────────────────────────────────────────────
# Used when SWING_STRATEGY_MODE = "mean_reversion"
# SL_ATR_MULT / TP_ATR_MULT / RSI_OVERSOLD / RSI_OVERBOUGHT are shared with classic.
MR_EMA_FAST       = 50     # Fast EMA for trend direction on TREND_TF
MR_EMA_SLOW       = 200    # Slow EMA for trend direction on TREND_TF
MR_BB_PERIOD      = 20     # Bollinger Band period on SIGNAL_TF
MR_BB_STD         = 2.0    # Bollinger Band standard deviation multiplier
MR_RSI_PERIOD     = 14     # RSI period on SIGNAL_TF
MR_ATR_PERIOD     = 14     # ATR period for SL/TP sizing
MR_ATR_MIN_FILTER = 0.5    # Skip if ATR < this × 50-bar average (low volatility filter)

# ─── Scalping Settings ────────────────────────────────────────────────────────
# Scalping uses its own tighter parameters and faster timeframes.

# Timeframes
SCALP_SIGNAL_TF = "M1"    # Entry timeframe
SCALP_TREND_TF  = "M5"    # Trend filter
SCALP_RANGE_TF  = "M15"   # Range/squeeze filter

# Risk (smaller per trade — scalping fires more often)
SCALP_RISK_PERCENT      = 0.5    # % balance per scalp trade
SCALP_MAX_OPEN_TRADES   = 3      # Max simultaneous scalp positions
SCALP_MAX_TRADES_SYMBOL = 1

# SL/TP tighter than swing (faster moves, smaller targets)
SCALP_SL_ATR_MULT    = 1.0   # SL = 1 × ATR(M1)
SCALP_TP_ATR_MULT    = 1.5   # TP = 1.5 × ATR(M1)  (RR ~1.5)
SCALP_TRAIL_ATR_MULT = 0.5   # Trail 0.5 × ATR

SCALP_MIN_RR = 1.2

# Faster indicator periods for M1 chart
SCALP_EMA_FAST    = 9
SCALP_EMA_SLOW    = 21
SCALP_ADX_PERIOD  = 7
SCALP_ADX_MIN     = 25      # Need stronger trend on M1

SCALP_RSI_PERIOD      = 7
SCALP_RSI_OVERBOUGHT  = 70
SCALP_RSI_OVERSOLD    = 30

SCALP_MACD_FAST   = 5
SCALP_MACD_SLOW   = 13
SCALP_MACD_SIGNAL = 4

SCALP_STOCH_K    = 3
SCALP_STOCH_D    = 2
SCALP_STOCH_SLOW = 2
SCALP_STOCH_OB   = 80
SCALP_STOCH_OS   = 20

SCALP_BB_PERIOD       = 10
SCALP_BB_STD          = 2.0
SCALP_BB_SQUEEZE_RATIO = 0.5   # Tighter squeeze threshold for M1

SCALP_ATR_PERIOD = 7

# Scalping does NOT require candle pattern (too slow for M1)
SCALP_USE_CANDLE_CONFIRM = False

# Only scalp during these UTC hours (Equiti UAE / GST = UTC+4)
#
# Session         UTC range    UAE (GST)
# ─────────────── ──────────── ───────────────
# Asian wind-down 03:00–07:00  07:00–11:00
# London open     08:00–09:00  12:00–13:00
# London          08:00–17:00  12:00–21:00  ← active
# London+NY ovlp  13:00–17:00  17:00–21:00  ← best for scalping
# NY session      13:00–22:00  17:00–02:00  ← active
#
# We scalp 08:00–22:00 UTC  →  12:00–02:00 GST (Equiti UAE platform hours)
# This covers full London + NY while skipping the thin Asian pre-session.
SCALP_ACTIVE_HOURS = list(range(8, 23))   # 08:00–22:59 UTC  (12:00–02:59 GST)
